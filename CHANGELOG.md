# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [1.0.0-beta.1] - 2026-12-21

First public beta.

### Added
- `ctg` command line: guided `setup`, `run` (the `ct` shortcut), `open`, `status`, `start`/`stop`/`restart`,
  `logs`, `pair`, `doctor` and `uninstall`.
- Live sessions inside tmux: `/screen` with a live view and keypad, `/type`, `/esc`, `/keys`, and Claude Code
  slash commands from Telegram.
- Activity feed that edits one message per task, and mirrors prompts typed on the Mac.
- Channel tools for Claude: `reply` (Markdown, files, `format`), `edit_message` and `react`.
- Images rendered on the Mac: wide tables and long documents (with a 📝 Text button), `/shot` terminal images and
  `/mac` screenshots.
- Compact status footer (model, context, 5-hour usage) built from the session transcript.
- Sessions from the phone: `/new`, `/attach`, `/kill`, `/sessions`, `/use`, `@C2` addressing.
- Headless sessions (`/bot`) with ✅/❌ permission buttons.
- Homebrew formula, launchd service and a Keychain-stored bot token.
