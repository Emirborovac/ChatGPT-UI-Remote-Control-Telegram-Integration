"""Audio helpers for the ChatGPT dictation pipeline.

Architecture: we don't try to inject audio at the browser/JS level (Camoufox
patches getUserMedia below the JS surface, and the page bypasses navigator.
mediaDevices). Instead we play audio through a real OS-level virtual mic
(VB-Audio Virtual Cable), so when Firefox's getUserMedia captures from
"CABLE Output", it really IS hearing audio.

Two functions:
  - transcode_to_wav_bytes:  Telegram OGG/Opus -> 48 kHz mono 16-bit PCM WAV
  - play_to_virtual_cable:   plays WAV bytes through the VB-Cable Input device
"""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import wave
from io import BytesIO

import numpy as np
import sounddevice as sd

WAV_RATE = 48_000

# Substrings to match against output device names. First match wins. Override
# via env var VIRTUAL_MIC_HINT (e.g. VIRTUAL_MIC_HINT="Line Out 1") if you're
# using a different VAC.
# We deliberately match ONLY "CABLE Input" — the generic "VB-Audio" substring
# also matches unrelated products like "VB-Audio Point" which would route to
# something other than the CABLE Output mic.
DEFAULT_VIRTUAL_CABLE_HINTS = ("CABLE Input",)


def have_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


async def transcode_to_wav_bytes(src_bytes: bytes) -> tuple[bytes, float]:
    """Telegram audio -> 48 kHz mono 16-bit PCM WAV. Returns (bytes, duration_s)."""
    if not have_ffmpeg():
        raise RuntimeError(
            "ffmpeg not found in PATH. Install ffmpeg to use voice messages."
        )

    fd, tmp_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-y",
            "-i", "pipe:0",
            "-ar", str(WAV_RATE),
            "-ac", "1",
            "-sample_fmt", "s16",
            "-f", "wav",
            tmp_path,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate(src_bytes)
        if proc.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed (rc={proc.returncode}): "
                f"{stderr.decode(errors='ignore')[:500]}"
            )

        with wave.open(tmp_path, "rb") as w:
            duration = w.getnframes() / float(w.getframerate())

        with open(tmp_path, "rb") as f:
            wav_bytes = f.read()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    return wav_bytes, duration


_HOSTAPI_PREFERENCE = ("Windows WASAPI", "Windows DirectSound", "MME")


def find_virtual_cable_output_devices() -> list[int]:
    """Return ALL matching virtual-cable playback devices, ordered by host-API
    preference (WASAPI > DirectSound > MME > others). The caller can iterate
    through them, falling back if one fails to open."""
    override = os.environ.get("VIRTUAL_MIC_HINT")
    hints = (override,) if override else DEFAULT_VIRTUAL_CABLE_HINTS

    devices = sd.query_devices()
    hostapis = sd.query_hostapis()

    matches: list[tuple[int, str]] = []  # (device_idx, hostapi_name)
    for idx, dev in enumerate(devices):
        if dev.get("max_output_channels", 0) <= 0:
            continue
        name = dev.get("name", "")
        if any(h in name for h in hints):
            api = hostapis[dev["hostapi"]]["name"]
            matches.append((idx, api))

    if not matches:
        available = [
            f"  [{i}] {d['name']} (out={d.get('max_output_channels', 0)})"
            for i, d in enumerate(devices)
            if d.get("max_output_channels", 0) > 0
        ]
        hint_msg = (
            f"matching env VIRTUAL_MIC_HINT={override!r}"
            if override else
            "matching VB-Audio Virtual Cable. Install from https://vb-audio.com/Cable/ "
            "and reboot, OR set env var VIRTUAL_MIC_HINT to the substring of an "
            "existing virtual-cable output device name"
        )
        raise RuntimeError(
            f"No virtual cable output device found ({hint_msg}). "
            "Available output devices:\n" + "\n".join(available)
        )

    # Order matches by host-API preference, putting unknown APIs at the end.
    def _rank(item: tuple[int, str]) -> int:
        try:
            return _HOSTAPI_PREFERENCE.index(item[1])
        except ValueError:
            return len(_HOSTAPI_PREFERENCE)
    matches.sort(key=_rank)
    return [idx for idx, _ in matches]


# Back-compat alias for callers that just want the top pick.
def find_virtual_cable_output_device() -> int:
    return find_virtual_cable_output_devices()[0]


async def play_to_virtual_cable(wav_bytes: bytes) -> float:
    """Play WAV bytes through the VB-Cable virtual mic. Returns the duration
    of audio actually played (in seconds). Blocks until playback is done.

    Tries every matching virtual-cable device in host-API preference order,
    falling back to the next one if PortAudio can't open it. This is the
    polite version of "ask sounddevice nicely; if it complains, try a
    different host API for the same device".
    """
    import logging
    log = logging.getLogger(__name__)

    with wave.open(BytesIO(wav_bytes), "rb") as w:
        sample_rate = w.getframerate()
        n_channels = w.getnchannels()
        sampwidth = w.getsampwidth()
        n_frames = w.getnframes()
        raw = w.readframes(n_frames)

    if sampwidth != 2:
        raise RuntimeError(f"unsupported sample width: {sampwidth} bytes")

    audio = np.frombuffer(raw, dtype=np.int16)
    if n_channels > 1:
        audio = audio.reshape(-1, n_channels)

    devices = find_virtual_cable_output_devices()
    duration = n_frames / float(sample_rate)
    loop = asyncio.get_running_loop()
    last_err: Exception | None = None

    for device_idx in devices:
        dev_name = sd.query_devices(device_idx).get("name", f"#{device_idx}")
        api_name = sd.query_hostapis(sd.query_devices(device_idx)["hostapi"])["name"]

        def _play_blocking(d=device_idx):
            sd.play(audio, samplerate=sample_rate, device=d, blocking=True)

        try:
            log.info("playing through device [%d] %s (%s)", device_idx, dev_name, api_name)
            await loop.run_in_executor(None, _play_blocking)
            return duration
        except Exception as e:
            log.warning(
                "device [%d] %s (%s) failed: %s — trying next", device_idx, dev_name, api_name, e
            )
            last_err = e

    raise RuntimeError(
        f"All virtual cable devices failed. Last error: {last_err}"
    )
