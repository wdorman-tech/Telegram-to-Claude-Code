# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "python-telegram-bot>=21.6",
#   "python-dotenv>=1.0",
# ]
# ///
"""
Telegram → Claude Code CLI bridge.

One whitelisted Telegram user. Each chat keeps a persistent Claude session
across messages. /clear drops the session id; the next message starts fresh.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env")


def _require(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        sys.stderr.write(
            f"\n✗ Missing required env var: {name}\n"
            f"  Run: python3 setup.py to configure.\n\n"
        )
        sys.exit(2)
    return v


TOKEN = _require("TELEGRAM_BOT_TOKEN")
USER_ID = int(_require("TELEGRAM_USER_ID"))
WORK_DIR = str(Path(_require("CLAUDE_WORK_DIR")).expanduser().resolve())

CLAUDE_BIN = os.environ.get("CLAUDE_BIN") or shutil.which("claude") or "claude"
MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-4-7")

FFMPEG_BIN = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
WHISPER_BIN = os.environ.get("WHISPER_BIN") or shutil.which("whisper-cli")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL")
VOICE_ENABLED = bool(
    FFMPEG_BIN
    and WHISPER_BIN
    and WHISPER_MODEL
    and Path(WHISPER_MODEL).exists()
)

SESSIONS_PATH = BASE / "sessions.json"
LOG_DIR = BASE / "logs"
MAX_TG_MSG = 4000
MAX_TG_FILE_BYTES = 20 * 1024 * 1024

LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "bot.log"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("tgbot")
logging.getLogger("httpx").setLevel(logging.WARNING)

claude_lock = asyncio.Lock()


def load_sessions() -> dict[str, str]:
    if SESSIONS_PATH.exists():
        try:
            return json.loads(SESSIONS_PATH.read_text())
        except json.JSONDecodeError:
            log.warning("sessions.json corrupt, starting fresh")
    return {}


def save_sessions(sessions: dict[str, str]) -> None:
    SESSIONS_PATH.write_text(json.dumps(sessions, indent=2))


def chunk(text: str, n: int = MAX_TG_MSG) -> list[str]:
    out: list[str] = []
    while len(text) > n:
        cut = text.rfind("\n", 0, n)
        if cut <= 0:
            cut = n
        out.append(text[:cut])
        text = text[cut:].lstrip("\n")
    if text:
        out.append(text)
    return out


def authorized(update: Update) -> bool:
    return bool(update.effective_user) and update.effective_user.id == USER_ID


async def cmd_start(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not authorized(update):
        return
    await update.message.reply_text(
        "Connected to Claude Code.\n"
        f"Working dir: {WORK_DIR}\n"
        f"Model: {MODEL}\n"
        f"Voice: {'on' if VOICE_ENABLED else 'off'}\n\n"
        "Send any message to start. /clear resets this chat's session."
    )


async def cmd_clear(update: Update, _ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not authorized(update):
        return
    sessions = load_sessions()
    chat_id = str(update.effective_chat.id)
    if chat_id in sessions:
        del sessions[chat_id]
        save_sessions(sessions)
    await update.message.reply_text("Session cleared.")


async def transcribe_voice(ogg_bytes: bytes) -> str | None:
    """OGG/Opus bytes -> text via ffmpeg (16kHz mono WAV) + whisper-cli."""
    with tempfile.TemporaryDirectory() as td:
        ogg_path = Path(td) / "voice.ogg"
        wav_path = Path(td) / "voice.wav"
        ogg_path.write_bytes(ogg_bytes)

        ff = await asyncio.create_subprocess_exec(
            FFMPEG_BIN, "-y", "-i", str(ogg_path),
            "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le",
            str(wav_path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, ff_err = await ff.communicate()
        if ff.returncode != 0:
            log.error("ffmpeg rc=%s: %s", ff.returncode, ff_err.decode(errors="replace")[:500])
            return None

        wh = await asyncio.create_subprocess_exec(
            WHISPER_BIN, "-m", WHISPER_MODEL,
            "-f", str(wav_path),
            "-nt", "-np",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        wh_out, wh_err = await wh.communicate()
        if wh.returncode != 0:
            log.error("whisper rc=%s: %s", wh.returncode, wh_err.decode(errors="replace")[:500])
            return None

        text = wh_out.decode(errors="replace").strip()
        return text or None


async def run_claude(update: Update, ctx: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    chat_id = str(update.effective_chat.id)
    sessions = load_sessions()

    cmd = [
        CLAUDE_BIN, "-p", text,
        "--add-dir", WORK_DIR,
        "--dangerously-skip-permissions",
        "--model", MODEL,
        "--output-format", "json",
    ]
    if chat_id in sessions:
        cmd += ["--resume", sessions[chat_id]]

    log.info("chat=%s len=%d resume=%s", chat_id, len(text), chat_id in sessions)

    try:
        await update.message.reply_text("Task received.")
    except Exception:
        pass

    async with claude_lock:
        try:
            await ctx.bot.send_chat_action(
                chat_id=update.effective_chat.id, action=ChatAction.TYPING
            )
        except Exception:
            pass

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=WORK_DIR,
        )
        stdout, stderr = await proc.communicate()

    if proc.returncode != 0:
        err = stderr.decode(errors="replace").strip() or "claude exited with no stderr"
        log.error("claude rc=%s: %s", proc.returncode, err[:2000])
        for piece in chunk(f"Error (rc={proc.returncode}):\n{err}"):
            await update.message.reply_text(piece)
        return

    try:
        parsed = json.loads(stdout.decode())
    except json.JSONDecodeError:
        log.exception("bad JSON from claude")
        await update.message.reply_text("Failed to parse Claude output.")
        return

    new_session = parsed.get("session_id")
    if new_session:
        sessions[chat_id] = new_session
        save_sessions(sessions)

    result_text = parsed.get("result") or "(empty response)"
    for piece in chunk(result_text):
        await update.message.reply_text(piece)


async def on_message(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not authorized(update):
        return
    await run_claude(update, ctx, update.message.text or "")


async def on_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE) -> None:
    if not authorized(update):
        return
    voice = update.message.voice
    if not voice:
        return

    if not VOICE_ENABLED:
        await update.message.reply_text(
            "Voice received, but transcription isn't configured on this host.\n"
            "Install ffmpeg + whisper.cpp and set WHISPER_MODEL in .env to enable. "
            "See the README for setup instructions."
        )
        return

    try:
        await ctx.bot.send_chat_action(
            chat_id=update.effective_chat.id, action=ChatAction.TYPING
        )
    except Exception:
        pass

    try:
        tg_file = await ctx.bot.get_file(voice.file_id)
        ogg_bytes = bytes(await tg_file.download_as_bytearray())
    except Exception:
        log.exception("voice download failed")
        await update.message.reply_text("[Voice message — download failed]")
        return

    log.info("voice chat=%s bytes=%d duration=%ss",
             update.effective_chat.id, len(ogg_bytes), voice.duration)

    text = await transcribe_voice(ogg_bytes)
    if not text:
        await update.message.reply_text("[Voice message — transcription failed]")
        return

    await update.message.reply_text(f"\U0001F3A4 {text}")
    await run_claude(update, ctx, text)


def main() -> None:
    if not Path(WORK_DIR).is_dir():
        sys.stderr.write(f"\n✗ CLAUDE_WORK_DIR does not exist: {WORK_DIR}\n\n")
        sys.exit(2)

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("clear", cmd_clear))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    log.info(
        "bot starting; user_id=%s work_dir=%s voice=%s model=%s",
        USER_ID, WORK_DIR, VOICE_ENABLED, MODEL,
    )
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
