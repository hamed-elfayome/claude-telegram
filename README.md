<p align="center">
  <img src="docs/banner.png" alt="Claude Code on Telegram: your terminal, in your pocket" width="100%">
</p>

<h1 align="center">Claude Code on Telegram</h1>

<p align="center">
  <b>Full control of Claude Code from your phone, not just a remote session.</b><br>
  The live terminal, any key, every slash command, new sessions in any folder and a running feed of every tool call, all through your own Telegram bot.
</p>

<p align="center">
  <img alt="Status: beta" src="https://img.shields.io/badge/status-beta-f2c94c?style=flat-square">
  <a href="LICENSE"><img alt="License: Apache 2.0" src="https://img.shields.io/badge/license-Apache_2.0-d97757?style=flat-square"></a>
  <img alt="Platform: macOS" src="https://img.shields.io/badge/platform-macOS-1f2330?style=flat-square&logo=apple&logoColor=white">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-2aabee?style=flat-square&logo=python&logoColor=white">
  <a href="https://github.com/hamed-elfayome/claude-telegram/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/hamed-elfayome/claude-telegram/ci.yml?branch=main&style=flat-square&label=tests"></a>
  <img alt="Dependencies: none" src="https://img.shields.io/badge/python_deps-none-4caf7d?style=flat-square">
</p>

<p align="center">
  <a href="https://www.buymeacoffee.com/hamedelfayome"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" height="44"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#full-power-not-just-a-remote-session">vs Remote Control</a> ·
  <a href="#features">Features</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#security">Security</a> ·
  <a href="#faq">FAQ</a>
</p>

> [!IMPORTANT]
> **Beta.** Everything described here works and is tested, but expect rough edges and changes between versions.
> Please [open an issue](https://github.com/hamed-elfayome/claude-telegram/issues/new/choose) with anything odd; `ctg doctor` output helps a lot.

---

## Get started in 3 steps

```bash
# 1. Install
brew install hamed-elfayome/tap/claude-telegram

# 2. Connect your bot (token from @BotFather, then pair)
ctg setup

# 3. In any project, use ct instead of claude
ct
```

Then on Telegram: **`/screen`** for the live terminal, **`/help`** for everything. More detail in [Quick start](#quick-start).

## Why

Claude Code does its best work on long tasks. You don't want to sit at your desk waiting for one permission prompt. Remote access gives you a conversation. **This gives you the terminal and everything around it.** See exactly what's on screen, answer the dialog that's blocking, run `/compact`, start a new session in another repo, reopen yesterday's conversation, and get back to your day.

It's built for one person: you, your Mac, your bot. Nothing runs in the cloud, and nothing outside your Mac and Telegram is involved.

## Full power, not just a remote session

Claude Code's built-in [Remote Control](https://code.claude.com/docs/en/remote-control) lets you continue a conversation from the Claude app. This project hands you **the whole machine's Claude Code**: the real terminal, every key, and the power to start, reopen and juggle sessions anywhere.

| From your phone | Remote Control | **Claude Code on Telegram** |
|---|:---:|:---:|
| Chat with a session, approve permissions, send files | ✓ | ✓ |
| See the **actual terminal screen**, live | — | ✓ |
| Press **any key**: Esc, arrows, menu choices, any dialog | — | ✓ |
| Run **every** slash command, including terminal-only ones like `/resume` | most | ✓ |
| **Start a session in any folder**, with nothing prepared on the Mac | only folders already serving | ✓ `/new` |
| **Reopen any past conversation** | from the terminal | ✓ `/attach` |
| Session **keeps running after you close the terminal** | goes offline | ✓ (`/new`, `ct --tmux`) |
| **Review code changes**: file list, coloured diffs, pages, PDF, `.patch` | diff pane | ✓ `/diff` |
| Juggle **many sessions** from one chat (`@C2 …`) | session list | ✓ |
| Rendered tables, **terminal and Mac screenshots**, pull any file (`/get`) | — | ✓ |
| Works with **API keys, Bedrock, Vertex** or a custom base URL | claude.ai login only | ✓ |

<sub>Based on Anthropic's [Remote Control documentation](https://code.claude.com/docs/en/remote-control) as of December 2026. "—" means the docs don't describe it.</sub>

## Features

| | |
|---|---|
| 🖥 **Live terminal** | `/screen` shows the real terminal and updates every 1.5 seconds. Its keypad has Esc, ↑ ↓, Enter, 1/2/3, Tab, Shift+Tab, Backspace and Ctrl+C, so you can answer any menu, permission prompt or plan approval. |
| ⌨️ **Type into the prompt** | `/type` sends your messages to the terminal as keystrokes, exactly as if you were at the keyboard. Multi-line text works. |
| ⚡ **Slash commands** | `/compact`, `/model`, `/clear`, `/context` and any other Claude Code command run in the session, and the screen opens so you see the result. |
| 📋 **Activity card** | Each task gets one monospace card that updates in place: every tool with `✓ ● ✗`, short paths and `+5 −2` for edits, then `✓ Done · 1:20 · 7 tools` with the files changed and a **Review changes** button. |
| 🔍 **Code review** | `/diff` (uncommitted), `/diff branch` (vs main), `/diff last`: a file list you page through, each file as a red/green Telegram diff block paged with ‹ ›, plus GitHub-style **Pages**, a **PDF** and the **.patch**. |
| 🎨 **Who said what** | Every message starts with the session's colour, project and branch: `● Claude Usage  ⎇ main · C1`. |
| 💬 **Chat mode** | Message Claude like a teammate. It replies with `reply`, can edit its own messages to show progress, and reacts to yours. |
| 🖼 **Big answers, phone-sized** | Long or code-heavy replies arrive as a summary card, a swipeable album of phone pages (numbered sections, highlighted code, real diffs) and a PDF on request. Wide tables become images. All rendered on your Mac by headless Chrome: no extra tokens. `/shot` sends the terminal as a picture, `/mac` a screenshot. |
| 📊 **Status footer** | `Opus 5.5 · ctx 12% · 5h 18%` under each reply, built from the session transcript. |
| 🗂 **Many sessions** | Start sessions from the phone (`/new`), switch between them (`/use C2`), send to one without switching (`@C2 …`) and reopen old conversations (`/attach`). |
| 🔐 **Permission relay** | Tool permission prompts arrive as ✅ / ❌ buttons. |
| 📎 **Files both ways** | Send photos and files to Claude; get files back with `/get` or from Claude directly. |

<p align="center">
  <img src="docs/rendered-table.png" width="560" alt="A wide table rendered as an image by the bridge"><br>
  <sub>A wide table, rendered on the Mac and sent as an image. The 📝 Text button sends the copyable version.</sub>
</p>

## Quick start

**Requirements:** macOS, [Claude Code](https://claude.com/claude-code), a Telegram account. Homebrew installs the rest.

```bash
brew install hamed-elfayome/tap/claude-telegram
ctg setup
```

<details>
<summary><b>Install without Homebrew</b></summary>

```bash
brew install tmux                       # required
brew install imagemagick                # optional, for images
git clone https://github.com/hamed-elfayome/claude-telegram ~/.claude-telegram-src
~/.claude-telegram-src/bin/ctg setup    # uses macOS's built-in Python 3.9+
```
</details>

`ctg setup` is a guided, two-minute setup that you can safely run again:

1. **Checks requirements:** Claude Code, tmux, and optionally Chrome and ImageMagick.
2. **Connects your bot.** In Telegram, open [@BotFather](https://t.me/BotFather), send `/newbot` and paste the token. It is stored in your **macOS Keychain**.
3. **Registers the channel** with Claude Code. It stays off in normal `claude` sessions.
4. **Starts the bridge** in the background with launchd, and again at every login.
5. **Pairs your account.** You send `/pair 123456` to your bot, and from then on it ignores everyone else.
6. **Adds the `ct` shortcut** to your shell.

Then, in any project:

```bash
ct            # instead of `claude`. Same flags: ct --resume, ct -c, ct --model …
ct --tmux     # also lets the phone see the screen and press keys (/screen, keypad, /type)
```

On Telegram, send `/help`.

> [!NOTE]
> The first time in a folder, Claude Code asks two things: whether you trust the folder, and whether to load the development channel. Answer them at the Mac or with the keypad on your phone.

## Usage

### On Telegram

| Command | What it does |
|---|---|
| *(any message)* | Chat with the active session |
| `/screen` | Live terminal with a keypad and 📸 |
| `/type` | Switch between chatting and typing into the prompt |
| `/compact` `/model` `/clear` … | Run a Claude Code command in the terminal (`//help` forces any command through) |
| `/esc` | Interrupt Claude, like pressing Esc |
| `/keys Down Down Enter` | Press any keys (tmux key names) |
| `/diff [work\|branch\|last]` | Review code changes: files, coloured diffs, pages, PDF, `.patch` |
| `/shot` | Send the terminal as an image |
| `/mac [2\|file]` | Send a screenshot of the Mac (display 2, or full resolution as a file) |
| `/sessions` | List sessions, with ▶ / 🖥 buttons |
| `/use C2` · `@C2 text` | Switch sessions · send to one without switching |
| `/new name ~/folder` | Start a new session from your phone |
| `/local` · `/attach 3` | List recent conversations · reopen one live |
| `/kill` | End the active session (with confirmation) |
| `/get path` | Download a file from the Mac |
| `/images auto\|text\|image` | When replies are rendered as images |
| `/footer on\|full\|off` | Status footer: compact, everything, or hidden |
| `/mirror on\|all\|off` | Activity feed for the sessions you use, all sessions, or none |

Send a **photo or file** and it is saved on the Mac, and its path is passed to Claude.

### On the Mac

```text
ct [claude args]       start Claude Code connected to Telegram (= ctg run), natively in your terminal
ct --tmux [args]       same, inside an invisible tmux: adds /screen, keypad, /type and slash commands from the phone
ctg open [name]        list / reopen sessions running in the background
ctg status             bridge, pairing and session overview
ctg start | stop | restart
ctg logs [-f]          bridge log
ctg pair               pair a different Telegram account
ctg doctor             check everything, with a fix for each problem
ctg uninstall [--purge]
```

`ct` runs Claude normally, so your terminal's own features (Warp blocks, native scrolling and selection) keep working. Sessions started with `ct --tmux` or from the phone (`/new`) run in tmux: they keep running when you close the window and stay reachable from your phone. `ctg open` brings them back. Inside a session, `Ctrl+]` then `d` leaves it running in the background. tmux uses `Ctrl+]` here because Claude Code uses `Ctrl+B`.

## Voice notes (optional)

```bash
ctg voice on      # one time: installs whisper.cpp and downloads a ~550 MB speech model
ctg voice off     # turn it off (add --purge to delete the model)
```

Send a voice note to your bot: it is transcribed on your Mac, the transcript appears under your note, and Claude gets it as text. Nothing is uploaded. Works best in English; other languages work, dialects less so. Off by default.

## How it works

```mermaid
flowchart LR
    T["📱 Telegram"] <-->|Bot API| B["Bridge<br/><sub>launchd service</sub>"]
    B <-->|unix socket| C["tgbridge channel<br/><sub>MCP server</sub>"]
    C <--> CC["Claude Code"]
    B -.->|capture screen · press keys| X["tmux"]
    X --- CC
    B -.->|read| J[("session<br/>transcript")]
```

- **`ct`** starts Claude Code (inside an invisible tmux with `--tmux`, or for sessions started from the phone) together with a small [channel](https://docs.anthropic.com/en/docs/claude-code) MCP server. The channel delivers your Telegram messages into the session and gives Claude `reply`, `edit_message` and `react` tools.
- **The bridge** is a single Python process with no third-party dependencies. It polls Telegram, routes messages, relays permission prompts and controls tmux for `/screen`, `/type`, the keypad and slash commands.
- **The activity feed and footer** come from reading the session's transcript, the same file Claude Code writes. Nothing is added to Claude's context.
- **Formatting follows fixed rules, not the model.** Normal replies stay copyable text. Tables with 4 or more columns, and long structured documents, are rendered to images by headless Chrome and ImageMagick.

<details>
<summary><b>Configuration</b></summary>

| Setting | Where | Default |
|---|---|---|
| Data folder | `CTG_HOME` | `~/.claude-telegram` |
| Bot token | Keychain service `claude-telegram` (`CTG_KEYCHAIN`) | set by `ctg setup` |
| Binaries | `CTG_CLAUDE`, `CTG_TMUX`, `CTG_MAGICK`, `CTG_CHROME` | found automatically |
| Default folder for `/new` | `default_cwd` in `config.json` | home folder |
| Context window for the footer | `context_window` in `config.json` | detected from the model |

Received files are saved in `~/.claude-telegram/inbox/<date>/`.
</details>

## Security

> [!WARNING]
> Whoever controls the paired Telegram account can control Claude Code on your Mac. Protect that account.

- **Turn on Telegram two-step verification:** Settings → Privacy and Security → Two-Step Verification.
- **One owner.** The bot answers only the paired account, only in private chats. Everyone else is ignored and logged.
- **No secrets on disk.** The bot token lives in the macOS Keychain. Data and sockets are readable only by you (`0700` / `0600`).
- **Claude Code's permissions still apply.** Prompts reach your phone as buttons, and an unanswered prompt is never approved automatically.
- **Replies can't be redirected.** Claude can only send messages to the paired account, whatever chat ID it passes.
- **Incoming files are sanitized.** File names are cleaned, so a crafted name can't write outside the inbox.
- **`/get` can send any file your user can read**, so keep that in mind if you share your phone.
- Claude Code warns about `--dangerously-load-development-channels` at each start. The flag is needed because this channel isn't on Anthropic's approved list. The channel is about 200 lines in [`src/channel_mcp.py`](src/channel_mcp.py), so you can read it.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## FAQ

<details>
<summary><b>How is this different from Claude Code's Remote Control?</b></summary>

Remote Control is Anthropic's official way to continue a conversation from the Claude app, with no setup. Claude Code on Telegram goes further: the real terminal screen and keypad, every slash command, new sessions in any folder, reopening any past conversation, sessions that survive closing the terminal, and support for API-key and cloud-provider logins. See the [comparison](#full-power-not-just-a-remote-session).
</details>

<details>
<summary><b>Does it use extra tokens?</b></summary>

No. Formatting, images, the activity feed and the footer are all done by the bridge on your Mac. The only addition to Claude's context is a short channel instruction, plus your Telegram messages.
</details>

<details>
<summary><b>A session shows "chat only"</b></summary>

It was started with plain `claude` (not connected) or with `ct` (connected, chat only). For the screen and keypad, exit it and run `ct --tmux --resume` to continue the same conversation with full control.
</details>

<details>
<summary><b><code>/mac</code> says the screenshot was blocked</b></summary>

Allow Python under System Settings → Privacy & Security → Screen & System Audio Recording, then try again.
</details>

<details>
<summary><b>No images</b></summary>

Install Google Chrome (or Chromium, Edge or Brave), and ImageMagick with `brew install imagemagick`. Everything else works without them.
</details>

<details>
<summary><b>Something isn't working</b></summary>

Run `ctg doctor`. It checks every piece and prints a fix for each problem. `ctg logs -f` shows the live log.
</details>

## Uninstall

```bash
ctg uninstall --purge          # service, channel, shortcut, data and token
brew uninstall claude-telegram
```

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Run the tests with `python3 -m unittest discover -s tests`.

## Support

If this saves you trips to your desk, you can [buy me a coffee](https://www.buymeacoffee.com/hamedelfayome) ☕. Stars and issues help too.

<a href="https://www.buymeacoffee.com/hamedelfayome"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" height="40"></a>

## License

[Apache License 2.0](LICENSE). See [NOTICE](NOTICE).

<sub>An independent open-source project, not affiliated with or endorsed by Anthropic or Telegram. "Claude" and "Claude Code" are trademarks of Anthropic PBC.</sub>
