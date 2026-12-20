# Security policy

This tool lets a Telegram account control Claude Code on a Mac, so security reports are taken seriously.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private
[security advisory form](https://github.com/hamed-elfayome/claude-telegram/security/advisories/new) instead.
Include the steps to reproduce, the impact, and the affected version (`ctg version`).
You'll get an acknowledgement within a few days.

## Scope

In scope:
- Bypassing pairing, so someone other than the paired account can use the bot.
- Making replies or files go to anyone other than the paired account.
- Writing outside the inbox through received files, or escalating through the local sockets.
- Anything that exposes the bot token.

Out of scope:
- Actions taken by the paired account itself. Controlling the Mac is the point of the tool.
- Behaviour of Claude Code, Telegram or macOS themselves.

## Hardening checklist for users

- Enable Telegram two-step verification.
- Keep Claude Code's permission prompts on; avoid `bypassPermissions` mode for sessions you drive from the phone.
- Run `ctg uninstall --purge` on machines you no longer use.
