#!/usr/bin/env python3
"""Build a local bank of Lichess puzzles (public domain) for the themes the coach teaches.

    python pipeline/lichess_bank.py --download     # first time: downloads lichess_db_puzzle.csv.zst
    python pipeline/lichess_bank.py                # rebuild data/lichess_bank.json from the downloaded file

Keeps well-rated, often-played puzzles between 600 and 2400, at most PER_BUCKET per (theme, 100-point band),
so the app can pick by weak motif and by difficulty (harder puzzles once your numbers are good).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL = "https://database.lichess.org/lichess_db_puzzle.csv.zst"
ZST = ROOT / "data" / "lichess_db_puzzle.csv.zst"
OUT = ROOT / "data" / "lichess_bank.json"
THEMES = {"fork", "hangingPiece", "pin", "skewer", "discoveredAttack", "mateIn1", "mateIn2", "mateIn3", "backRankMate",
          "trappedPiece", "deflection", "attraction", "capturingDefender", "intermezzo", "xRayAttack", "doubleCheck",
          "interference", "clearance", "quietMove", "promotion", "advancedPawn", "equality"}
PER_BUCKET = 40
MIN_POPULARITY, MIN_PLAYS = 85, 300


def download() -> None:
    ZST.parent.mkdir(exist_ok=True)
    print(f"Downloading {URL} (a few hundred MB; one time only)...")
    with urllib.request.urlopen(URL) as r, open(ZST, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if done % (50 << 20) < (1 << 20):
                print(f"  {done >> 20} MB" + (f" of {total >> 20} MB" if total else ""), flush=True)
    print("Download complete.")


def rows(path: Path):
    if path.suffix == ".zst":
        import zstandard
        fh = zstandard.ZstdDecompressor().stream_reader(open(path, "rb"))
        text = io.TextIOWrapper(fh, encoding="utf-8")
    else:
        text = open(path, encoding="utf-8")
    yield from csv.DictReader(text)


def build(path: Path) -> None:
    buckets: Counter = Counter()
    keep = []
    for n, r in enumerate(rows(path), 1):
        try:
            rating, pop, plays = int(r["Rating"]), int(r["Popularity"]), int(r["NbPlays"])
        except (KeyError, ValueError):
            continue
        if not 600 <= rating <= 2400 or pop < MIN_POPULARITY or plays < MIN_PLAYS:
            continue
        themes = r["Themes"].split()
        main = next((t for t in themes if t in THEMES), None)
        if not main:
            continue
        key = (main, rating // 100)
        if buckets[key] >= PER_BUCKET:
            continue
        buckets[key] += 1
        keep.append([r["PuzzleId"], r["FEN"], r["Moves"], rating, r["Themes"]])
        if n % 1_000_000 == 0:
            print(f"  scanned {n:,} puzzles, kept {len(keep):,}", flush=True)
    OUT.write_text(json.dumps(keep))
    print(f"Lichess bank: {len(keep):,} puzzles across {len({k[0] for k in buckets})} themes -> {OUT}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--download", action="store_true", help="download the Lichess puzzle file first")
    ap.add_argument("--csv", help="build from this CSV instead (testing)")
    a = ap.parse_args()
    if a.download and not ZST.exists():
        download()
    src = Path(a.csv) if a.csv else ZST
    if not src.exists():
        sys.exit("No Lichess puzzle file yet. Run: python pipeline/lichess_bank.py --download")
    build(src)


if __name__ == "__main__":
    main()
