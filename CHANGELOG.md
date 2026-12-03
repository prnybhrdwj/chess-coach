# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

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
