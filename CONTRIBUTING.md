# Contributing

Thanks for helping. The most useful contributions are often the smallest. For example, reporting one position where the coach named a tactic wrong.

## Report a wrong tactic

Use the **[Wrong tactic](https://github.com/prnybhrdwj/chess-coach/issues/new?template=wrong_tactic.yml)** issue form. Include the Chess.com game link and the move number. Each confirmed report is added to `tests/known_cases.py`, so the mistake can't come back.

## Set up for development

```bash
git clone https://github.com/<you>/chess-coach.git && cd chess-coach
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pip install --ignore-requires-python chess-puzzler   # Lichess tagger; works on Python 3.9+
```

You also need a Stockfish binary. `bash run.sh` downloads Stockfish 17.1 on macOS. On Linux, use your package manager or the [official releases](https://github.com/official-stockfish/Stockfish/releases).

## Run the tests

```bash
python tests/known_cases.py /path/to/stockfish     # positions with known answers
python tests/puzzle_quality.py /path/to/stockfish  # puzzles the quality gate must keep or drop
node tests/check_app_data.mjs app/data             # every puzzle in the app plays legally
```

The [Tests workflow](.github/workflows/tests.yml) runs both on every pull request. It also runs the whole pipeline on the four fixture games in `tests/fixture_games.json`, with no network needed.

## Where things live

| Path | What it does |
|---|---|
| `pipeline/diagnose.py` | Fetches games, runs Stockfish and finds missed or allowed tactics. Detection thresholds are at the top of the file. |
| `pipeline/motifs.py` | Detectors the Lichess tagger doesn't cover: quiet moves, overloading, stalemate traps, pawn endings… |
| `pipeline/build_app.py` | Turns moments into puzzles and stats (`app/data/*.json`). |
| `pipeline/quality.py` | The puzzle quality gate (only-move rule). |
| `pipeline/lichess_bank.py` | Optional Lichess puzzle bank for harder practice. |
| `pipeline/serve.py` | Small local server for using the app from a phone on home Wi-Fi. |
| `app/` | The phone web app: plain HTML and JavaScript modules, no build step. |
| `eval/` | Labelling tools for measuring precision and recall; `flags.py` checks puzzle reports. |
| `.github/workflows/coach.yml` | The nightly GitHub job that analyses games and publishes the app. |

Using an AI coding agent? Point it at [AGENTS.md](AGENTS.md) first.

## Guidelines

- **Detector changes:**
  - Keep `tests/known_cases.py` passing.
  - Add a case for the position you fixed.
  - If you have labels of your own, re-score with `eval/score_labels.py`.
- **Precision first.** A coach that teaches a fake tactic does more harm than one that misses a real one. If a detector isn't sure, leave the moment as "Unclassified".
- **No new runtime services.** The app must keep working as static files with no accounts, no tracking and no API keys.
- **Keep dependencies few.** Discuss a new dependency in an issue first.
- **Style:** Python follows PEP 8 with type hints where they help. JavaScript is plain ES modules. Match the code around your change.
- **Commits and PRs:** one change per pull request, with a short description of what changed and why.

## Licence

By contributing, you agree that your contribution is licensed under the project's [AGPL-3.0 licence](LICENSE).

## Code of conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
