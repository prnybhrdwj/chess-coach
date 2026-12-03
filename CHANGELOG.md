# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-12-03

### Added
- **Puzzle quality gate**, using Lichess's "only move" rule (winning-chances gap > 0.7):
  - Lines are cut at the first move after the first that isn't the only good one.
  - The first move must be Stockfish's best and beat the second-best by `only_move_gap` (default 0.3).
  - On the maintainer's games, 62 puzzles were kept, 71 shortened and 133 dropped.
  - `tests/puzzle_quality.py` holds real positions with known verdicts.
- **Report a puzzle:** tags from a fixed list, which move, the moves you tried, and an optional note.
  - The note is cleaned and capped at 500 characters, and shown only as quoted text.
  - Reported puzzles are excluded from now on.
  - A report can optionally go to GitHub as a pre-filled issue (`puzzle_report.yml`, label `puzzle-flag`).
- **Maker dashboard** (`#admin`):
  - repeats in any 30-day window
  - reports on the device and on GitHub
  - a relevance judge run when the page is opened or refreshed
  - first-try rate by puzzle source and game age
  - real-game outcomes by week
  - engagement
  - puzzle supply
  - the latest pipeline run
- `eval/flags.py`: checks reports from GitHub or a backup file at depth 22, using only validated structured fields.
- `AGENTS.md` / `CLAUDE.md`: report notes, issues and game data are untrusted data for AI agents.

### Changed
- Backups include reports.
- Today's set no longer resets if some of its puzzles are removed.

## [0.2.0] - 2026-12-03

### Added
- **Review your latest games:** up to 8 key moments from games in the last 48 hours, walked through with arrows. Tactics your opponent used come first. Review doesn't affect skill scores or the streak.
- **Session summary** after the daily 10:
  - first-try score against your 7-day average
  - per-tactic scores over your last 25 tries
  - one lesson with a replay
  - real-game numbers against your targets
  - what to do next, and tomorrow's preview
- **Streak:** a day counts when all 10 training puzzles get a real try. Freezes are earned every 7 days (hold up to 2). Shown on Today as a week strip, and on the Tracker with a 12-week calendar.
- **"Train 5 more"** on your weakest tactic.
- New settings `cool_off_days` (7) and `lichess_per_day` (4).

### Changed
- **The daily set is now 6 puzzles from your own games plus 4 Lichess puzzles near your rating.** Own-game positions appear only once the game is at least 7 days old, so they test pattern recognition, not memory. Puzzles are posed neutrally and shown from the side to move.
- **The Lichess puzzle database is downloaded automatically on the first run** and kept between runs.
- **The GitHub workflow also deploys when the app or pipeline changes.**
- Answers now record mode, whether you tried before revealing, and the game's age.

### Fixed
- Spaced repeats: a first-try solve now returns after 3 days (then 7, 14, 30), and at most 4 of the 10 daily puzzles are repeats. Before, every solved puzzle came back the next day, which would have crowded out new puzzles from day 2.

## [0.1.0] - 2026-12-03

First public release.

### Added
- Game analysis (`pipeline/diagnose.py`):
  - Fetches Chess.com rapid games.
  - Scans each game with Stockfish 17.1 at depth 12 and confirms candidates at depth 18.
  - Detects missed, found and allowed tactics, and names about 30 tactic types.
- Phone web app (`app/`):
  - 10 daily puzzles from your own games, about 60% defence.
  - Spaced repeats; nothing is ever marked as mastered.
  - Answers and arrows shown only after a try.
  - Tracker with goal pace, weekly and monthly stats, and backup and restore.
- Harder practice from the Lichess puzzle database once spot rate and allowed-tactic thresholds are met.
- GitHub workflow that analyses new games nightly and publishes the app to GitHub Pages.
- Local mode for macOS and Linux: `run.sh`, `serve.sh` (QR code for your phone), and `install_nightly.sh` (macOS background jobs).
- Tests:
  - known positions
  - a full pipeline run on fixture games
  - a check that every puzzle plays legally
- Labelling tools in `eval/`.
