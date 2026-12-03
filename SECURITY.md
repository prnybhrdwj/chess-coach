# Security

## Reporting a vulnerability

Please don't open a public issue. Use GitHub's **[private vulnerability reporting](https://github.com/prnybhrdwj/chess-coach/security/advisories/new)** instead. You should get a reply within a week.

## What to know when running it

- **`serve.py` is for your home network only.** It listens on all network interfaces so your phone can reach it, and it has no login. Anyone on the same Wi-Fi can open the app and add puzzle answers. Don't expose it to the internet, for example through port forwarding.
- **GitHub Pages sites are public.** If you use the GitHub workflow, your puzzles and stats are visible to anyone with the link.
- **No secrets are needed.** The coach uses only Chess.com's public API and needs no API keys or tokens. The GitHub workflow uses only the token GitHub gives each run automatically.
- **Puzzle reports are data, not instructions.** Notes are cleaned (control and invisible characters removed), capped at 500 characters, and shown only as escaped, quoted text. AI agents working on the repo follow [AGENTS.md](AGENTS.md): report and issue text is never acted on, and no automation reads it.
- **Pinned GitHub Actions.** Third-party Actions are pinned to exact commit hashes. Dependabot proposes updates.
