"""Camoufox-driven ChatGPT web client.

Camoufox is a Firefox-based browser purpose-built for undetected automation.

For voice messages, audio is fed to the page via a real OS-level virtual
microphone (VB-Audio Virtual Cable). Python plays the transcoded WAV to
"CABLE Input"; Camoufox/Firefox captures from "CABLE Output" via its normal
getUserMedia call. No JS injection — Camoufox patches getUserMedia below the
JS surface anyway, so OS-level routing is the only thing that works.

One persistent context. asyncio.Lock serialises sends. Each ask() starts a
fresh chat.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

from camoufox.async_api import AsyncCamoufox
from playwright.async_api import (
    BrowserContext,
    Page,
    TimeoutError as PWTimeout,
)

from audio_utils import play_to_virtual_cable, transcode_to_wav_bytes
from cookies_loader import load_netscape_cookies

log = logging.getLogger(__name__)

PROMPT_SELECTOR = "#prompt-textarea"
NEW_CHAT_SELECTOR = '[data-testid="create-new-chat-button"]'
DICTATION_START_SELECTOR = 'button[aria-label="Start dictation"]'
DICTATION_SUBMIT_SELECTOR = 'button[aria-label="Submit dictation"]'
DICTATION_CANCEL_SELECTOR = 'button[aria-label="Cancel dictation"]'
ASSISTANT_SECTION_SELECTOR = 'section[data-turn="assistant"]'
ASSISTANT_MSG_SELECTOR = 'div[data-message-author-role="assistant"]'
COPY_BTN_SELECTOR = '[data-testid="copy-turn-action-button"]'


class ChatGPTClient:
    def __init__(
        self,
        cookies_path: str,
        url: str = "https://chatgpt.com/",
        headless: bool = False,
        response_timeout: int = 300,
        user_data_dir: str = ".camoufox-profile",
    ) -> None:
        self.cookies_path = cookies_path
        self.url = url
        self.headless = headless
        self.response_timeout = response_timeout
        self.user_data_dir = Path(user_data_dir).resolve()

        self._camoufox: Optional[AsyncCamoufox] = None
        self._ctx: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        first_run = not self.user_data_dir.exists()

        cookies_to_inject: list[dict] | None = None
        if first_run:
            cp = Path(self.cookies_path)
            if not cp.exists():
                raise RuntimeError(f"Cookies file not found: {cp}")
            if cp.stat().st_size == 0:
                raise RuntimeError(
                    f"Cookies file is empty: {cp}. "
                    "Re-export cookies.txt while logged into chatgpt.com."
                )
            cookies_to_inject = load_netscape_cookies(self.cookies_path)
            if not cookies_to_inject:
                raise RuntimeError(
                    f"No chatgpt.com cookies found in {cp}. "
                    "Re-export cookies.txt while logged into chatgpt.com."
                )

        self.user_data_dir.mkdir(parents=True, exist_ok=True)

        self._camoufox = AsyncCamoufox(
            headless=self.headless,
            persistent_context=True,
            user_data_dir=str(self.user_data_dir),
            humanize=True,
            geoip=True,
            locale=["en-US"],
            os=["windows"],
            # Auto-grant mic to chatgpt.com without prompting.
            firefox_user_prefs={
                "media.navigator.permission.disabled": True,
                "permissions.default.microphone": 1,
            },
        )
        self._ctx = await self._camoufox.__aenter__()

        if first_run and cookies_to_inject is not None:
            log.info("first run — injecting %d cookies", len(cookies_to_inject))
            await self._ctx.add_cookies(cookies_to_inject)
        else:
            log.info("reusing persistent profile at %s", self.user_data_dir)

        pages = self._ctx.pages
        self._page = pages[0] if pages else await self._ctx.new_page()

        await self._page.goto(self.url, wait_until="domcontentloaded")

        try:
            await self._page.wait_for_selector(
                PROMPT_SELECTOR, timeout=60_000, state="attached"
            )
        except PWTimeout:
            try:
                shot = Path("debug-startup.png").resolve()
                await self._page.screenshot(path=str(shot), full_page=True)
                log.warning("composer not visible. screenshot at %s", shot)
            except Exception:
                pass
            raise RuntimeError(
                "Composer never appeared. Look at the browser window — most "
                "likely a Cloudflare challenge or login wall. Solve it once; "
                "the persistent profile will remember."
            )
        log.info("ChatGPT ready")

    async def stop(self) -> None:
        try:
            if self._camoufox is not None:
                await self._camoufox.__aexit__(None, None, None)
        except Exception:
            log.exception("error during shutdown")

    async def ask(self, prompt: str) -> str:
        if not self._page:
            raise RuntimeError("client not started")
        async with self._lock:
            return await self._ask_locked(prompt)

    async def ask_audio(self, audio_bytes: bytes) -> tuple[str, str]:
        """Audio -> dictation -> ChatGPT reply.

        Returns (transcribed_text, reply_text).
        """
        if not self._page:
            raise RuntimeError("client not started")
        async with self._lock:
            return await self._ask_audio_locked(audio_bytes)

    async def _ask_locked(self, prompt: str) -> str:
        page = self._page
        assert page is not None

        await self._new_chat()
        await page.wait_for_selector(PROMPT_SELECTOR, timeout=30_000, state="attached")

        composer = page.locator(PROMPT_SELECTOR)
        await composer.click()
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Delete")

        lines = prompt.split("\n")
        for i, line in enumerate(lines):
            if i > 0:
                await page.keyboard.press("Shift+Enter")
            if line:
                await page.keyboard.type(line, delay=18)

        return await self._submit_and_wait_reply()

    async def _ask_audio_locked(self, audio_bytes: bytes) -> tuple[str, str]:
        page = self._page
        assert page is not None

        # 1. Transcode Telegram OGG/Opus -> 48 kHz mono PCM WAV.
        wav_bytes, duration = await transcode_to_wav_bytes(audio_bytes)
        log.info("audio transcoded: %.2fs (%d bytes)", duration, len(wav_bytes))

        # 2. Fresh chat.
        await self._new_chat()
        await page.wait_for_selector(PROMPT_SELECTOR, timeout=30_000, state="attached")

        # 3. Start dictation via Ctrl+Shift+D. Real keyboard event = real
        #    user activation, no popover/tooltip interception.
        await page.locator("body").click(position={"x": 1, "y": 1}, timeout=5_000)
        await asyncio.sleep(0.1)
        await page.keyboard.press("Control+Shift+D")

        # 4. Wait for the recording UI (Submit button) — proves dictation
        #    actually started.
        try:
            await page.wait_for_selector(
                DICTATION_SUBMIT_SELECTOR, timeout=8_000, state="attached"
            )
        except PWTimeout:
            raise RuntimeError(
                "Ctrl+Shift+D didn't start dictation. ChatGPT may have changed "
                "the shortcut, or the page didn't have keyboard focus."
            )

        # Small settle delay so Firefox's audio capture is fully running
        # before we start playing audio into the virtual mic.
        await asyncio.sleep(0.4)

        # 5. Play the audio through VB-Cable. Firefox is recording from
        #    "CABLE Output", so it'll hear exactly what we play to "CABLE
        #    Input". Blocks until playback finishes.
        log.info("playing %.2fs of audio through virtual mic", duration)
        await play_to_virtual_cable(wav_bytes)

        # Buffer so ChatGPT's voice activity detection flushes the tail.
        await asyncio.sleep(1.0)

        # 6. Stop dictation. Ctrl+Shift+D toggles, so pressing it again
        #    stops AND submits in one step. Re-focus the page first so the
        #    keyboard event lands.
        await page.locator("body").click(position={"x": 1, "y": 1}, timeout=5_000)
        await asyncio.sleep(0.1)
        await page.keyboard.press("Control+Shift+D")
        await asyncio.sleep(0.5)

        # If the Submit button is still hanging around, the toggle didn't
        # auto-submit — click it as fallback.
        if await page.locator(DICTATION_SUBMIT_SELECTOR).count() > 0:
            log.info("Ctrl+Shift+D didn't submit — clicking Submit button")
            submit_btn = page.locator(DICTATION_SUBMIT_SELECTOR).first
            try:
                await page.mouse.move(10, 10)
                await asyncio.sleep(0.2)
                await submit_btn.click(force=True, timeout=5_000)
            except Exception as e:
                log.warning("force click on Submit dictation failed (%s); JS fallback", e)
                await page.evaluate(
                    "() => document.querySelector('button[aria-label=\"Submit dictation\"]')?.click()"
                )

        # 7. Wait for the transcript to appear in the composer.
        try:
            await page.wait_for_function(
                """(sel) => {
                    const el = document.querySelector(sel);
                    if (!el) return false;
                    return (el.innerText || el.textContent || "").trim().length > 0;
                }""",
                arg=PROMPT_SELECTOR,
                timeout=20_000,
            )
        except PWTimeout:
            raise RuntimeError(
                "Dictation produced no text. Check that:\n"
                "  - VB-Cable is installed and selected as Firefox's mic for chatgpt.com.\n"
                "  - The audio actually reached CABLE Input (try playing through it manually).\n"
                "  - Your Telegram voice note has audible content."
            )

        transcribed = await page.evaluate(
            """(sel) => {
                const el = document.querySelector(sel);
                return el ? (el.innerText || el.textContent || "") : "";
            }""",
            PROMPT_SELECTOR,
        )
        transcribed = (transcribed or "").strip()
        log.info("dictation transcript: %r", transcribed[:120])

        # 8. Submit the transcript, wait for ChatGPT's reply.
        await page.locator(PROMPT_SELECTOR).click()
        reply = await self._submit_and_wait_reply()
        return transcribed, reply

    async def _new_chat(self) -> None:
        page = self._page
        assert page is not None
        try:
            btn = page.locator(NEW_CHAT_SELECTOR).first
            if await btn.count() > 0:
                await btn.click(timeout=5_000)
            else:
                await page.goto(self.url, wait_until="domcontentloaded")
        except Exception:
            await page.goto(self.url, wait_until="domcontentloaded")

    async def _submit_and_wait_reply(self) -> str:
        page = self._page
        assert page is not None

        sections_before = await page.locator(ASSISTANT_SECTION_SELECTOR).count()
        await page.keyboard.press("Enter")

        await page.wait_for_function(
            """(args) => document.querySelectorAll(args.sel).length > args.before""",
            arg={"sel": ASSISTANT_SECTION_SELECTOR, "before": sections_before},
            timeout=30_000,
        )

        stable_text = await page.evaluate(
            """async ({sectionSel, msgSel, copySel, timeoutMs, stableMs}) => {
                const start = Date.now();
                let lastText = "";
                let stableSince = 0;
                const readText = (section) => {
                    const msg = section && section.querySelector('div[data-message-author-role="assistant"]');
                    const md = msg && msg.querySelector('.markdown');
                    if (md) return md.innerText;
                    return msg ? msg.innerText : "";
                };
                while (Date.now() - start < timeoutMs) {
                    const sections = document.querySelectorAll(sectionSel);
                    const last = sections[sections.length - 1];
                    const text = readText(last);
                    const copyBtn = last ? last.querySelector(copySel) : null;
                    const msg = last ? last.querySelector(msgSel) : null;
                    const md = msg ? msg.querySelector('.markdown') : null;
                    const hasLastNode = md ? !!md.querySelector('[data-is-last-node]') : false;
                    const doneSignal = !!copyBtn || hasLastNode;

                    if (text === lastText && text.length > 0) {
                        if (!stableSince) stableSince = Date.now();
                        if (Date.now() - stableSince >= stableMs && doneSignal) {
                            return text;
                        }
                    } else {
                        lastText = text;
                        stableSince = 0;
                    }
                    await new Promise(r => setTimeout(r, 400));
                }
                const sections = document.querySelectorAll(sectionSel);
                return readText(sections[sections.length - 1]);
            }""",
            {
                "sectionSel": ASSISTANT_SECTION_SELECTOR,
                "msgSel": ASSISTANT_MSG_SELECTOR,
                "copySel": COPY_BTN_SELECTOR,
                "timeoutMs": self.response_timeout * 1000,
                "stableMs": 2500,
            },
        )

        return (stable_text or "").strip()
