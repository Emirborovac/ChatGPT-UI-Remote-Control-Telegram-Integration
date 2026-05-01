"""Telegram bot entrypoint. Forwards each message (text or voice) to ChatGPT
via Camoufox."""
from __future__ import annotations

import asyncio
import logging
import os
from io import BytesIO
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv

from chatgpt_client import ChatGPTClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("bot")

TG_MAX = 4000


def chunks(s: str, size: int = TG_MAX):
    for i in range(0, len(s), size):
        yield s[i : i + size]


async def main() -> None:
    load_dotenv()
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN not set (see .env.example)")

    cookies_path = os.environ.get("COOKIES_FILE", "cookies.txt")
    if not Path(cookies_path).exists():
        raise SystemExit(f"Cookies file not found: {cookies_path}")

    url = os.environ.get("CHATGPT_URL", "https://chatgpt.com/")
    headless = os.environ.get("HEADLESS", "false").lower() == "true"
    response_timeout = int(os.environ.get("RESPONSE_TIMEOUT_SECONDS", "300"))
    user_data_dir = os.environ.get("USER_DATA_DIR", ".camoufox-profile")

    client = ChatGPTClient(
        cookies_path=cookies_path,
        url=url,
        headless=headless,
        response_timeout=response_timeout,
        user_data_dir=user_data_dir,
    )
    await client.start()

    bot = Bot(token=token)
    dp = Dispatcher()

    @dp.message(CommandStart())
    async def start(msg: Message) -> None:
        await msg.answer(
            "Hi. Send me text or a voice note and I'll run it through your ChatGPT account."
        )

    @dp.message(F.text)
    async def on_text(msg: Message) -> None:
        prompt = msg.text or ""
        log.info("text from=%s len=%d",
                 msg.from_user.id if msg.from_user else "?", len(prompt))
        await bot.send_chat_action(msg.chat.id, "typing")
        try:
            reply = await client.ask(prompt)
        except Exception as e:
            log.exception("ask failed")
            await msg.answer(f"Error: {e}")
            return

        if not reply:
            await msg.answer("(empty response)")
            return
        for part in chunks(reply):
            await msg.answer(part)

    @dp.message(F.voice | F.audio)
    async def on_voice(msg: Message) -> None:
        media = msg.voice or msg.audio
        if media is None:
            return
        log.info(
            "voice from=%s duration=%ss size=%s",
            msg.from_user.id if msg.from_user else "?",
            getattr(media, "duration", "?"),
            getattr(media, "file_size", "?"),
        )
        await bot.send_chat_action(msg.chat.id, "typing")

        try:
            file = await bot.get_file(media.file_id)
            buf = BytesIO()
            await bot.download_file(file.file_path, destination=buf)
            audio_bytes = buf.getvalue()
        except Exception as e:
            log.exception("voice download failed")
            await msg.answer(f"Couldn't download the voice message: {e}")
            return

        try:
            transcript, reply = await client.ask_audio(audio_bytes)
        except Exception as e:
            log.exception("ask_audio failed")
            await msg.answer(f"Error: {e}")
            return

        if transcript:
            await msg.answer(f"\u2192 {transcript}")
        if not reply:
            await msg.answer("(empty response)")
            return
        for part in chunks(reply):
            await msg.answer(part)

    try:
        log.info("bot polling")
        await dp.start_polling(bot)
    finally:
        await client.stop()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
