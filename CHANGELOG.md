# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [1.0.0-beta.3] - 2026-12-21

### Added
- Optional voice notes: `ctg voice on` installs whisper.cpp and downloads Whisper large-v3-turbo (~550 MB, one
  time); voice notes are then transcribed on the Mac and sent to Claude as text, with the transcript shown under
  the note. `ctg voice off [--purge]`, `/voice` on the phone, and a line in `ctg doctor`. Off by default.

## [1.0.0-beta.2] - 2026-12-21

### Added
- Code review on the phone: `/diff`, `/diff branch`, `/diff last`, and a **Review changes** button after each turn.
  Paged file list, red/green Telegram diff blocks paged by lines (nothing dropped), GitHub-style page album with
  line numbers, PDF and `.patch`. Branch review covers tracked changes only; untracked binaries never hide source files.
- Big replies: a summary card (title, first paragraph, numbered contents), a swipeable album of phone pages
  (1290 px, sharp in Telegram), and **Text version** / **PDF** buttons that survive bridge restarts.
- Session identity on every message: colour dot, project, branch and session number.
- Activity card in monospace with aligned tools, folder-aware path shortening, `+/−` per edit and a per-turn
  change summary built from Claude Code's own edit records (no git needed).
- Structured permission prompts: the exact Bash command highlighted, or the edit as a red/green diff.

### Changed
- `ct` / `ctg run` now runs Claude natively in your terminal (keeps Warp and other terminal features);
  `ct --tmux` opts into the remote screen, keypad and typing. Sessions started from the phone still use tmux.
- Claude is told to summarise code changes instead of pasting whole diffs.
- Rejected HTML messages are logged and resent as plain text instead of silently disappearing.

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
