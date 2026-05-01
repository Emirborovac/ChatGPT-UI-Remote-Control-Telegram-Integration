# ChatGPT via Telegram

> A self-hosted Telegram bot that controls your **own** ChatGPT account through a real browser, so you can chat from anywhere using your existing Plus/Pro subscription — **no OpenAI API key, no per-token billing**.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#contributing)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-lightgrey.svg)](#requirements)

<!-- TODO(screenshot): hero shot. A Telegram chat with the bot showing a couple
     of text exchanges plus one voice-note exchange, with the transcript line
     visible. Save as docs/hero.png and uncomment below. -->
<!-- ![Hero](docs/hero.png) -->

---

## What it does

- Send a **text** message in Telegram → the bot drives ChatGPT and pipes the answer back.
- Send a **voice note** → the bot feeds it into ChatGPT's dictation via a virtual microphone, ChatGPT transcribes and answers, you get both the transcript and the reply.
- Each message starts a fresh ChatGPT chat. State stays clean.
- Uses **your** ChatGPT subscription — Free, Plus, or Pro — through the real web UI.

## Why this exists

The official OpenAI API charges per token. If you already pay for ChatGPT Plus or Pro, you're paying a flat monthly rate for unlimited use of frontier models in the web UI. This bot lets you use that same flat-rate subscription **from anywhere** — your phone, a friend's PC, a Telegram desktop client — without paying *again* for API calls.

A 30-second voice exchange via the API costs roughly the price of a token bill plus Whisper transcription. Through this bot, it costs **$0 on top of your subscription**.

## How it works

```
   Telegram                  Python                  Camoufox                chatgpt.com
      │                         │                  (Firefox stealth)             │
      │ ─── text/voice ───────► │                       │                        │
      │                         │ ── playwright ──────► │                        │
      │                         │                       │ ─── opens ───────────► │
      │                         │                       │                        │
      │ ◄─── reply ──────────── │ ◄── reads DOM ─────── │ ◄── streams reply ──── │
```

For voice messages, the audio is delivered through an **OS-level virtual microphone**, not via JavaScript injection:

```
Telegram OGG/Opus
       │
       ▼ ffmpeg
48 kHz mono PCM WAV
       │
       ▼ sounddevice (Python)
"CABLE Input"  ─── VB-Audio routes ───►  "CABLE Output"
                                              │
                                              ▼
                            Firefox getUserMedia hears it
                                              │
                                              ▼
                              ChatGPT dictation transcribes
```

Why the OS-level virtual mic and not a JavaScript hook? Stealth browsers like Camoufox patch `getUserMedia` *below* the JS surface — every JS-level override is bypassed. The only reliable way to feed audio into the page is to actually feed it into a real microphone device. VB-Audio Virtual Cable provides exactly that pairing: a fake speaker that's wired straight to a fake microphone.

## Requirements

| | |
|---|---|
| **OS** | Windows 10 / 11 (VB-Audio Virtual Cable is Windows-only; Linux/macOS users can adapt with PulseAudio loopback or BlackHole) |
| **Python** | 3.11 or newer |
| **Browser** | none — the bot ships its own (Camoufox, downloaded automatically) |
| **Audio** | ffmpeg on PATH, VB-Audio Virtual Cable installed |
| **Telegram** | a bot token from [@BotFather](https://t.me/botfather) |
| **ChatGPT** | a logged-in account (Free / Plus / Pro all work) |

## Setup

### 1. Clone & install

```powershell
git clone https://github.com/Emirborovac/ChatGPT-UI-Remote-Control-Telegram-Integration.git
cd ChatGPT-UI-Remote-Control-Telegram-Integration

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m camoufox fetch
```

`camoufox fetch` downloads the Firefox-derived browser binary and a GeoIP database (~150 MB). One-time.

### 2. Install ffmpeg

```powershell
winget install Gyan.FFmpeg
# Restart your shell so ffmpeg is on PATH:
ffmpeg -version
```

### 3. Install VB-Audio Virtual Cable (for voice messages)

Skip this section if you only need text.

1. Download <https://vb-audio.com/Cable/>.
2. Right-click `VBCABLE_Setup_x64.exe` → Properties → tick **Unblock** → OK.
3. Right-click → **Run as administrator** → click **Install Driver**.
4. **Reboot Windows.** The driver doesn't activate until restart.

Verify:

```powershell
python -c "import sounddevice as sd; print(sd.query_devices())"
```

You should see two new lines containing `CABLE Input (VB-Audio Virtual Cable)` (output side) and `CABLE Output (VB-Audio Virtual Cable)` (input side).

### 4. Set Windows microphone to CABLE Output

Settings → System → Sound → Input → set the default microphone to **CABLE Output (VB-Audio Virtual Cable)**.

This makes Camoufox's `getUserMedia` listen to our virtual cable instead of your real mic.

> **Heads-up**: other apps that need a real mic (calls, OBS, Discord) will need their input switched manually if you don't change Windows back. Most apps let you pick a per-app input device in their own settings.

<!-- TODO(screenshot): Windows 11 Sound settings with "CABLE Output (VB-Audio Virtual Cable)"
     selected as the default Input device. Save as docs/sound-settings.png. -->

### 5. Get a Telegram bot token

1. Open [@BotFather](https://t.me/botfather) in Telegram.
2. Send `/newbot`, follow the prompts.
3. Copy the token (looks like `1234567890:ABCdef...`).

### 6. Export your ChatGPT cookies

While logged into [chatgpt.com](https://chatgpt.com) **in your normal browser**:

1. Install the [Get cookies.txt LOCALLY](https://chrome.google.com/webstore/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) Chrome extension. (Important: get the "LOCALLY" one — older similar-named extensions exfiltrate cookies.)
2. Click the extension → **Export** → save the file as `cookies.txt` in this project's folder.

The bot only uses `chatgpt.com` cookies; the rest are ignored.

### 7. Configure environment

```powershell
Copy-Item .env.example .env
notepad .env
```

Set at minimum:

```
TELEGRAM_BOT_TOKEN=your_token_from_botfather
```

### 8. Run

```powershell
python main.py
```

Expected output on first run:

```
INFO chatgpt_client: first run — injecting 27 cookies
INFO chatgpt_client: ChatGPT ready
INFO bot: bot polling
```

A Camoufox window opens with chatgpt.com loaded. Send a message to your Telegram bot. You should get a reply within a few seconds.

<!-- TODO(screenshot): clean terminal output of a successful first launch.
     Save as docs/first-run.png. -->

## Usage

### Text

Just send any text to your bot. Each message starts a fresh ChatGPT chat. Replies over 4000 characters are split across multiple Telegram messages.

<!-- TODO(screenshot): Telegram chat showing two or three text Q&A exchanges.
     Save as docs/text-demo.png. -->

### Voice

Send a Telegram voice note. The bot:

1. Downloads the audio.
2. Transcodes Opus → WAV via ffmpeg.
3. Triggers ChatGPT dictation with `Ctrl+Shift+D`.
4. Plays the audio through your virtual mic.
5. Stops dictation with another `Ctrl+Shift+D`.
6. ChatGPT inserts the transcript into the composer; the bot submits it.
7. You get both the transcript (prefixed with `→`) and the reply.

<!-- TODO(animated): a short GIF or MP4 of the voice flow — record yourself
     sending a voice note in Telegram, the bot processing it, and the reply
     coming back. Save as docs/voice-demo.gif and link below. -->

## Configuration

All settings are in `.env`. Defaults shown:

| Variable | Default | Purpose |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | *(required)* | Token from @BotFather |
| `CHATGPT_URL` | `https://chatgpt.com/` | Endpoint to navigate to |
| `HEADLESS` | `false` | Set to `true` once Cloudflare clearance is in the profile |
| `COOKIES_FILE` | `cookies.txt` | Path to Netscape-format cookies |
| `RESPONSE_TIMEOUT_SECONDS` | `300` | Max wait for a single ChatGPT reply |
| `USER_DATA_DIR` | `.camoufox-profile` | Where the persistent Firefox profile lives |
| `VIRTUAL_MIC_HINT` | (auto-detect `CABLE Input`) | Override if you use a different VAC, e.g. `Line Out 1` for Intelligo VAC |

## Project layout

```
.
├── main.py             # Telegram bot entrypoint (aiogram)
├── chatgpt_client.py   # Camoufox + ChatGPT page automation
├── audio_utils.py      # ffmpeg transcode + virtual-cable playback
├── cookies_loader.py   # Netscape cookies.txt parser
├── requirements.txt
├── .env.example
└── cookies.txt         # YOU provide this (gitignored)
```

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Composer never appeared` | Cookies expired, or Cloudflare is challenging your IP | Run with `HEADLESS=false`, solve the challenge once in the window. The persistent profile remembers it. |
| `Cookies file is empty` | Re-export went wrong | Re-export with the `Get cookies.txt LOCALLY` extension while genuinely logged in. Verify the file is non-empty. |
| `No virtual cable output device found` | VB-Cable not installed, or you didn't reboot after install | Reinstall as Administrator, **reboot**. |
| `Dictation produced no text` | Real mic still active, or your voice note is silent | Confirm Windows default Input is `CABLE Output`. |
| `PortAudioError: Unanticipated host error` | Another app has the device exclusively | Close OBS, Discord, Zoom, anything recording mic. The bot also auto-falls-back through host APIs (WASAPI → DirectSound → MME). |
| Bot is slow / Cloudflare challenges every load | Your IP is on a datacenter range | Use a residential connection. VPNs, VPS hosts, and corporate networks frequently get auto-challenged. |
| `audio transcoded: 44739s` for a 2s voice note | Bug we already fixed; you're on an old version | Pull latest |

## Stack

| Layer | Tool | Why |
|---|---|---|
| Browser | [Camoufox](https://github.com/daijro/camoufox) | Firefox-based, stealth-patched at the binary level — ChatGPT's bot detection sees a normal user |
| Automation | Playwright (via Camoufox) | Standard, well-documented page automation |
| Audio bridge | [VB-Audio Virtual Cable](https://vb-audio.com/Cable/) | OS-level virtual mic; works regardless of browser internals |
| Transcoding | [ffmpeg](https://ffmpeg.org/) | Telegram's Opus → PCM WAV |
| Telegram | [aiogram 3](https://github.com/aiogram/aiogram) | Modern async Telegram bot framework |

## Limitations & disclaimers

- **Automating ChatGPT's web UI likely violates [OpenAI's Terms of Service](https://openai.com/policies/terms-of-use/).** This is a personal-use experiment. The risk — including possible account suspension — is on you.
- **ChatGPT's UI changes.** Selectors, keyboard shortcuts, and dictation behaviour can break overnight. Pull requests for selector fixes are extremely welcome.
- **Voice dictation has an undocumented length cap** (around 60 seconds in our testing). Long voice notes get cut off.
- **Cloudflare flags datacenter IPs.** This bot needs a residential network to be reliable. VPS-hosted setups will hit captcha walls.
- **Windows-only out of the box** because of VB-Cable. Linux ports could swap in PulseAudio's `module-loopback`; macOS could use [BlackHole](https://github.com/ExistentialAudio/BlackHole). The `audio_utils.find_virtual_cable_output_devices()` function is the only thing that needs adapting — it's small.

## Contributing

PRs welcome. Most useful contributions:

- **Selector fixes** when ChatGPT's DOM changes.
- **Cross-platform audio backends** (BlackHole, PulseAudio).
- **More robust dictation handling** for languages other than English.
- **Bug reports** with the relevant log output.

## License

[MIT](LICENSE) — do whatever you want with it; no warranty.

## Acknowledgements

- [daijro/camoufox](https://github.com/daijro/camoufox) for the stealth Firefox build.
- [VB-Audio](https://vb-audio.com/) for the free Virtual Cable.
- [aiogram](https://github.com/aiogram/aiogram) for the bot framework.
