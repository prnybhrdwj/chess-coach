# Chess Coach

[![Tests](https://github.com/prnybhrdwj/chess-coach/actions/workflows/tests.yml/badge.svg)](https://github.com/prnybhrdwj/chess-coach/actions/workflows/tests.yml)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)

**Tactics puzzles made from your own mistakes.**

Generic puzzle sets train generic patterns. This coach reads your Chess.com games and runs Stockfish over every move. It finds the moments where you **missed** a short tactic, or **allowed** your opponent one, and turns those moments into a daily set of 10 puzzles on your phone.

It runs free on GitHub or on your own computer. No accounts, no ads, and no AI calls at runtime.

![Four screens: today's puzzles, a defence puzzle, the answer with arrows, and the progress tracker](docs/screenshots/overview.png)

## What you get

- **10 puzzles a day from your own games.**
  - About 60% are defence: *"You played 9...Be6. How does White punish it?"*
  - The rest are attack: *"Your move. Find the strongest continuation."*
  - You find the move yourself. The answer and arrows appear only after a try.
- **Tactics tracked as skills**: forks, pins, skewers, back-rank weaknesses and about 30 more. Your weakest ones come up most.
- **Nothing is ever "mastered".** Solved puzzles come back after 1, 3, 7, 14 and 30 days; missed ones come back tomorrow.
- **Harder practice when you're ready.** When you spot most of your chances and rarely give tactics away, it mixes in [Lichess puzzles](https://database.lichess.org/#puzzles) above your level.
- **A tracker**:
  - your rating goal and pace
  - spot rate (tactics found out of chances)
  - tactics allowed per game, by week and month
  - the three tactics that cost you most each week
  - every game with its score

## Set it up

### Option A: on GitHub (free, nothing to install)

GitHub runs the analysis every night and hosts the app, so your computer can stay off.

1. Click **Use this template → Create a new repository**, or fork this repo.
2. In your new repo, edit `config.json`:
   - your Chess.com username
   - your time zone
   - your rating goal
3. Go to **Settings → Pages**. Under *Build and deployment*, set **Source** to **GitHub Actions**.
4. Go to **Actions → Update coach → Run workflow**. The first run analyses about 100 recent rapid games, which took 12 minutes for the maintainer. After that, it runs every night and only analyses new games, which takes a few minutes.
5. On your phone, open `https://<your-github-username>.github.io/<repo-name>/`, then use **Share → Add to Home Screen**.

> **Privacy:** GitHub Pages sites are public. Anyone with the link can see your puzzles and stats. Your games are already public on Chess.com. Your puzzle answers stay on your phone (see [Your progress](#your-progress)).

### Option B: on your own computer (private)

Requires macOS or Linux, with Python 3.9+ and curl.

```bash
git clone https://github.com/prnybhrdwj/chess-coach.git && cd chess-coach
nano config.json        # set "user" to your Chess.com username
bash run.sh             # sets up Python, downloads Stockfish 17.1, analyses ~100 recent games
bash serve.sh           # prints a link and QR code for your phone (same Wi-Fi)
```

On a Mac, `bash install_nightly.sh` keeps it updated every night and serves the app whenever the Mac is awake. `--remove` undoes it.

Keep the folder outside Documents, Desktop and Downloads. macOS blocks background jobs from reading those folders.

On Linux, install Stockfish yourself (e.g. `apt install stockfish`); `run.sh` uses it if it's on your PATH.

## Settings

`config.json`:

```json
{
  "user": "your_chess_com_name",
  "timezone": "Asia/Kolkata",
  "goal_rating": 1500,
  "goal_date": "2026-12-31",
  "puzzles_per_day": 10,
  "harder_when": {"spot_rate": 0.7, "allowed_per_game": 0.5}
}
```

`harder_when` turns on Lichess puzzles about 200 points above your level. Both conditions must hold over the last 4 weeks:

- you found at least 70% of your tactical chances
- you allowed at most 0.5 tactics per game

The Lichess puzzle database is downloaded once:

- On GitHub: run the workflow with *Also download Lichess puzzles* ticked.
- Locally: `bash run.sh --lichess`.

## How it works

```
Chess.com API ──► diagnose.py ──► build_app.py ──► app/ (static phone web app)
                  Stockfish 17.1     puzzles, stats      GitHub Pages or serve.py
```

1. **Fetch.** `pipeline/diagnose.py` downloads your rated rapid games from Chess.com's public API. It keeps every game and fetches only new months.
2. **Find the moments.** Stockfish scores every position at depth 12, and each candidate is confirmed at depth 18. A moment counts when:
   - you had a short forcing win: mate in 3 or fewer, or at least 2 points of material won within 5 plies, with at most one quiet move
   - or your move handed your opponent one
   - and the swing in winning chances is big enough to matter
3. **Name the tactic.** Each moment is tagged with the open-source Lichess puzzle tagger ([chess-puzzler](https://pypi.org/project/chess-puzzler/)) plus extra detectors in `pipeline/motifs.py`. The extra detectors cover quiet moves, discovered checks, overloading, stalemate traps, won pawn endings and more.
4. **Build the app.** `pipeline/build_app.py` turns the moments into puzzles and stats, as JSON in `app/data/`. The app is plain HTML and JavaScript, with [chess.js](https://github.com/jhlywa/chess.js) for move rules. There's no build step.

### How accurate is it?

The maintainer hand-labelled a random sample of 45 flagged and skipped moments from their own games, using the tools in [`eval/`](eval/).

| Measure | Result |
|---|---|
| Precision: flagged moments that really were tactics | 97% |
| Motif accuracy: right tactic name | 96% |
| Miss rate: skipped mistakes that hid a tactic | 13% |

It's a small sample from one ~1100-rated player, so treat these numbers as a direction, not a guarantee. If the coach gets a tactic wrong, please [report it](https://github.com/prnybhrdwj/chess-coach/issues/new?template=wrong_tactic.yml). Every report becomes a test case.

### Tactics it recognises

- **Patterns:**
  - Fork (double attack)
  - Discovered attack, Discovered check, Double check
  - Pin, Skewer, X-ray, Battery
  - Removing the defender, Overloading, Deflection, Decoy, Interference, Clearance
  - Back-rank weakness, Smothered mate, Perpetual check
  - Zwischenzug, Underpromotion
- **Endgames:** Stalemate (avoid it), Stalemate trick, Trade into a won pawn ending, Push the passed pawn.
- **Basics:** Free piece, Winning capture, Mate in 1/2/3, Mate threat, Trapped piece, Promotion, Quiet move.
- **Not yet:** Windmill, Zugzwang, Desperado. Contributions welcome.

## Your progress

Your puzzle answers are saved in the browser on your phone.

- **Back it up.** Use **Tracker → Your progress → Back up** now and then, and **Restore** on a new phone.
- **Add the app to your Home Screen.** On iPhone, Safari can clear a website's saved data if you don't visit it for a while. Home Screen apps are exempt from that rule.
- **Running it locally?** With `serve.py`, answers are also saved on your computer, in `data/attempts.json`.

## Troubleshooting

- **The workflow says Chess.com answered HTTP 403.** Chess.com sits behind Cloudflare, which sometimes blocks cloud servers. The coach keeps your existing puzzles, so nothing breaks. If it keeps happening, run the coach on your own computer (Option B).
- **The scheduled run stopped.** GitHub pauses scheduled workflows in public repos after 60 days without activity. Re-enable it from the Actions tab.
- **The phone can't open the local link.**
  - Check the phone and computer are on the same Wi-Fi.
  - Check the computer is awake.
  - Check that Python is allowed through the firewall.
- **macOS blocks Stockfish.** Run `xattr -dr com.apple.quarantine engine`.

## Contributing

Bug reports, wrong-tactic reports and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits

- [Stockfish](https://stockfishchess.org) (GPL-3.0): downloaded at setup, not bundled.
- [python-chess](https://github.com/niklasf/python-chess) (GPL-3.0).
- [chess-puzzler](https://pypi.org/project/chess-puzzler/), Lichess's puzzle tagger (AGPL-3.0).
- [chess.js](https://github.com/jhlywa/chess.js) (BSD-2-Clause): bundled in `app/vendor/` with its licence.
- [Lichess puzzle database](https://database.lichess.org/#puzzles) (CC0).
- Game data from the [Chess.com Published-Data API](https://www.chess.com/news/view/published-data-api). This project is not affiliated with Chess.com or Lichess.

## Licence

[AGPL-3.0](LICENSE). You can use, change and share it. If you run a modified version for other people, you must share your changes under the same licence.
