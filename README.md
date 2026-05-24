# Telegram → Claude Code

**Talk to your local Claude Code from anywhere via Telegram.**

Turn any Telegram chat into a Claude Code session pointed at a directory you choose — a project, a notes vault, your home folder, anything on your machine. Send a message from your phone, get the work done on your laptop.

```
[ Telegram chat ]  ←→  [ bot.py on your machine ]  ←→  [ claude -p "..." ]
```

- **One whitelisted user.** Only your Telegram user ID can talk to the bot. Everyone else gets silence.
- **Persistent sessions per chat.** Each Telegram chat keeps its own Claude session, so you can run parallel threads of work in different chats.
- **Voice in.** (Optional) Send a voice memo — local whisper.cpp transcribes it, then Claude takes it from there.
- **All local.** Nothing leaves your machine except what Claude Code itself sends to Anthropic.

---

## Install in 60 seconds

### 1. Prerequisites

You need three things on the machine that will run the bot:

| What | Why | Install |
|---|---|---|
| **[Claude Code](https://docs.anthropic.com/en/docs/claude-code)** | The thing the bot drives | Follow the official install + login |
| **Python 3.11+** | Bot runtime | Most systems have it; otherwise `brew install python` |
| **[uv](https://docs.astral.sh/uv/)** | One-line dependency manager | `brew install uv` or `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

Then grab two values from Telegram:

- **Bot token** — message [@BotFather](https://t.me/BotFather), send `/newbot`, follow the prompts, copy the token.
- **Your user ID** — message [@userinfobot](https://t.me/userinfobot), send `/start`, copy the number it replies with.

### 2. Clone and configure

```bash
git clone https://github.com/wdorman-tech/Telegram-to-Claude-Code.git
cd Telegram-to-Claude-Code
python3 setup.py
```

The wizard asks three questions:

1. **Telegram bot token** (from BotFather)
2. **Your Telegram user ID** (from userinfobot)
3. **Working directory** — the local directory Claude Code will work in

It writes a `.env` (chmod 600) and you're done.

### 3. Run it

```bash
uv run bot.py
```

Open your bot in Telegram, send `/start`, then talk to it like you would Claude Code in a terminal.

---

## Usage

| In chat | What happens |
|---|---|
| Any text message | Sent to `claude -p` as a prompt; reply comes back to the chat |
| `/start` | Connection check — shows working dir, model, voice status |
| `/clear` | Drops this chat's Claude session — next message starts fresh |
| Voice memo | Transcribed locally (if voice is configured), then sent to Claude |

Each chat has its own persistent session, so:
- Use the bot's DM for your main thread of work.
- Spin up a separate group chat (with only you in it) for a parallel project.
- `/clear` in any chat to reset without affecting the others.

---

## Run persistently

The bot is a long-running process. Pick whichever fits your OS.

### macOS (launchd)

Create `~/Library/LaunchAgents/com.you.telegram-to-claude.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.you.telegram-to-claude</string>
  <key>ProgramArguments</key>
  <array>
    <string>/PATH/TO/uv</string>
    <string>run</string>
    <string>/PATH/TO/Telegram-to-Claude-Code/bot.py</string>
  </array>
  <key>WorkingDirectory</key><string>/PATH/TO/Telegram-to-Claude-Code</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/PATH/TO/Telegram-to-Claude-Code/logs/launchd-stdout.log</string>
  <key>StandardErrorPath</key><string>/PATH/TO/Telegram-to-Claude-Code/logs/launchd-stderr.log</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
</dict>
</plist>
```

Then:
```bash
launchctl load ~/Library/LaunchAgents/com.you.telegram-to-claude.plist
launchctl start com.you.telegram-to-claude
```

> Replace `/PATH/TO/uv` with the output of `which uv`, and `/PATH/TO/Telegram-to-Claude-Code` with the absolute path to this repo.

### Linux (systemd)

Create `~/.config/systemd/user/telegram-to-claude.service`:

```ini
[Unit]
Description=Telegram → Claude Code bridge
After=network-online.target

[Service]
WorkingDirectory=/PATH/TO/Telegram-to-Claude-Code
ExecStart=/PATH/TO/uv run /PATH/TO/Telegram-to-Claude-Code/bot.py
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

Then:
```bash
systemctl --user daemon-reload
systemctl --user enable --now telegram-to-claude
```

---

## Voice transcription (optional)

To turn on voice-memo support, install ffmpeg, whisper.cpp, and a Whisper model — then add the paths to `.env`.

```bash
brew install ffmpeg whisper-cpp
mkdir -p ~/.local/share/whisper-cpp
curl -L -o ~/.local/share/whisper-cpp/ggml-base.en.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin
```

Then in `.env`:

```bash
FFMPEG_BIN=/opt/homebrew/bin/ffmpeg
WHISPER_BIN=/opt/homebrew/bin/whisper-cli
WHISPER_MODEL=/Users/you/.local/share/whisper-cpp/ggml-base.en.bin
```

Restart the bot — `/start` should now show `Voice: on`.

---

## Configuration reference

All values live in `.env`. The setup wizard handles the required ones; the rest are optional overrides.

| Variable | Required | Default | Notes |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | yes | — | From @BotFather |
| `TELEGRAM_USER_ID` | yes | — | Only this user can talk to the bot |
| `CLAUDE_WORK_DIR` | yes | — | Absolute path; Claude is `cd`'d here and given `--add-dir` access |
| `CLAUDE_BIN` | no | `which claude` | Override if `claude` isn't on PATH for the bot's process |
| `CLAUDE_MODEL` | no | `claude-opus-4-7` | Any Claude model ID |
| `FFMPEG_BIN` | no | `which ffmpeg` | Required for voice |
| `WHISPER_BIN` | no | `which whisper-cli` | Required for voice |
| `WHISPER_MODEL` | no | — | Path to a ggml whisper model; required for voice |

---

## Security

This bot is a remote shell into Claude Code on your machine. Read this before you run it.

- **The bot launches Claude with `--dangerously-skip-permissions`** because there's no interactive prompt over Telegram. Anything you tell the bot, Claude will execute against `CLAUDE_WORK_DIR` (and only `CLAUDE_WORK_DIR`) without asking.
- **The bot is locked to ONE Telegram user ID.** Other users sending messages get no response — but if your bot token leaks, an attacker can swap their own user ID in and send commands. Treat the bot token like an SSH key.
- **`.env` is git-ignored** and written with `chmod 600`. Don't commit it. Don't paste it anywhere.
- **Choose `CLAUDE_WORK_DIR` deliberately.** Pointing it at `~` or `/` gives Claude access to everything in that tree. Prefer a specific project or notes directory.

---

## Troubleshooting

**`Missing required env var: ...` on startup**
→ Run `python3 setup.py` to write `.env`.

**Bot starts but Telegram messages get no reply**
→ Make sure you're messaging from the same Telegram account whose user ID is in `.env`. The bot silently ignores other users by design.

**`claude: command not found` in the bot logs**
→ Either install Claude Code, or set `CLAUDE_BIN=/full/path/to/claude` in `.env`. When running under launchd/systemd the bot's `PATH` is minimal, so the absolute path is usually the right fix.

**Voice messages reply "transcription isn't configured"**
→ See [Voice transcription](#voice-transcription-optional). All three vars (`FFMPEG_BIN`, `WHISPER_BIN`, `WHISPER_MODEL`) must point to existing files.

**Logs**
→ `logs/bot.log` next to `bot.py`. `tail -f logs/bot.log` while you debug.

---

## How it works

`bot.py` is ~250 lines. The interesting bits:

1. **Auth gate** — every handler calls `authorized(update)` first; non-matching user IDs return silently.
2. **Per-chat session map** — `sessions.json` maps `chat_id → claude_session_id`. New chats start fresh; existing chats resume via `claude --resume <id>`. `/clear` removes the entry.
3. **One Claude at a time** — an `asyncio.Lock` serializes calls into `claude -p` so concurrent messages from different chats don't race.
4. **JSON output mode** — `claude --output-format json` gives us a structured payload including the new `session_id` to persist.

---

## License

MIT — see [LICENSE](LICENSE).
