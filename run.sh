#!/usr/bin/env bash
# Chess Coach: fetch new Chess.com games, analyse them, rebuild the phone app's data.
# Usage:  bash run.sh              (first run downloads ~100 games; later runs only new ones)
#         bash run.sh --lichess    (re-download the Lichess puzzles; the first run downloads them anyway)
#         bash run.sh --nightly    (what the nightly job runs: quiet, no prompts)
set -euo pipefail
cd "$(dirname "$0")"

NIGHTLY=0; LICHESS=0
for a in "$@"; do
  case "$a" in
    --nightly) NIGHTLY=1 ;;
    --lichess) LICHESS=1 ;;
  esac
done
SF_TAG="sf_17.1"
say() { echo "[$(date '+%H:%M')] $*"; }

say "1/4 Python"
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1; then PY="$(command -v "$c")"; break; fi
done
if [ -z "$PY" ]; then echo "Python 3 isn't installed. Run: xcode-select --install"; exit 1; fi
if [ ! -x .venv/bin/python ]; then "$PY" -m venv .venv; fi
if [ ! -f .venv/.deps-ok ] || [ requirements.txt -nt .venv/.deps-ok ]; then
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q -r requirements.txt
  # Lichess's puzzle tagger declares Python 3.10+, but runs fine on 3.9 (tested).
  .venv/bin/python -m pip install -q --ignore-requires-python chess-puzzler
  touch .venv/.deps-ok
fi

say "2/4 Stockfish"
SF=""
if command -v stockfish >/dev/null 2>&1; then SF="$(command -v stockfish)"; fi
if [ -z "$SF" ]; then
  if [ "$(uname -m)" = "arm64" ]; then ASSETS="stockfish-macos-m1-apple-silicon"
  else ASSETS="stockfish-macos-x86-64-avx2 stockfish-macos-x86-64"; fi
  for A in $ASSETS; do
    BIN="engine/stockfish/$A"
    if [ ! -x "$BIN" ]; then
      echo "Downloading Stockfish 17.1 ($A) from GitHub..."
      mkdir -p engine
      curl -fsSL -o engine/sf.tar "https://github.com/official-stockfish/Stockfish/releases/download/$SF_TAG/$A.tar"
      tar -xf engine/sf.tar -C engine && rm -f engine/sf.tar
      chmod +x "$BIN"
    fi
    if echo "quit" | "$BIN" >/dev/null 2>&1; then SF="$BIN"; break; fi
  done
fi
if [ -z "$SF" ]; then echo "Couldn't get Stockfish running. Try: brew install stockfish"; exit 1; fi

USER_NAME="$(.venv/bin/python -c 'import json;print(json.load(open("config.json"))["user"])')"
say "3/4 New games for $USER_NAME, then analysis"
.venv/bin/python pipeline/diagnose.py --user "$USER_NAME" --stockfish "$SF"

if [ "$LICHESS" = 1 ] || [ ! -f data/lichess_bank.json ]; then
  say "Lichess puzzles (one-time download, a few hundred MB)"
  .venv/bin/python pipeline/lichess_bank.py --download || echo "Lichess download failed; your own puzzles still work. Try again with: bash run.sh --lichess"
fi

say "4/4 Phone app data"
.venv/bin/python pipeline/build_app.py --stockfish "$SF"

if [ "$NIGHTLY" = 0 ]; then
  echo
  echo "Done. To open the coach on your phone: bash serve.sh"
  echo "To keep it updated every night and always reachable: bash install_nightly.sh"
fi
