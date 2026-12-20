# Contributing

Thanks for helping. This project aims to stay **small, dependency-free and easy to audit**. Every pull request is
reviewed with that in mind.

## Setup

```bash
git clone https://github.com/hamed-elfayome/claude-telegram && cd claude-telegram
python3 -m unittest discover -s tests      # offline: no bot, no Keychain, no network
```

To try changes against a real bot without touching an existing install, use a separate data folder and Keychain
entry:

```bash
CTG_HOME=~/.claude-telegram-dev CTG_KEYCHAIN=claude-telegram-dev ./bin/ctg setup
```

## Guidelines

- **Standard library only**, and Python 3.9 compatible (macOS's built-in Python).
- **No tokens for formatting.** Anything that can be decided by rules is done in the bridge, not by the model.
- **Security first.** Never widen who the bot answers, where replies go, or what reaches the sockets.
- Keep phone output scannable: one activity message per task, compact footers, no message floods.
- Add a test in `tests/` for logic that can be tested offline.

## Layout

| Path | Purpose |
|---|---|
| `src/bridge.py` | Telegram bot: routing, commands, activity feed, permissions, screen |
| `src/channel_mcp.py` | MCP channel loaded into Claude Code (`reply`, `edit_message`, `react`) |
| `src/tgapi.py` | Telegram API client, Markdown → Telegram HTML, safe splitting |
| `src/render.py` | Markdown and terminal → PNG (headless Chrome + ImageMagick) |
| `src/term.py` | tmux: capture the screen, press keys, start sessions |
| `src/ctg.py` | The `ctg` command line |
| `src/paths.py` | Locations and binary discovery |
