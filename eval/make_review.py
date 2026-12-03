#!/usr/bin/env python3
"""Build the review page used to label a sample of the coach's output.

Samples moments from output/moments.json:
  * flagged moments (missed / allowed / found) -> "is this a real tactic, and is the motif right?"  (precision)
  * "other mistakes" the coach skipped        -> "was there a short tactic here after all?"      (recall)
and writes eval/review.html (one self-contained page) plus eval/review_items.json.
"""
from __future__ import annotations

import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import chess
import chess.svg

ROOT = Path(__file__).resolve().parent.parent
N_MISSED, N_ALLOWED, N_FOUND, N_OTHER_BIG, N_OTHER_SMALL = 12, 12, 6, 10, 5
SEED = 7

GREEN, RED, ORANGE, GREY = "#2f9e44", "#e03131", "#f08c00", "#868e96"
TYPE_LABEL = {"spot_missed": "Missed tactic", "spot_found": "Found tactic",
              "guard_allowed": "Allowed tactic", "other_mistake": "Skipped mistake"}


def sq(m: chess.Move):
    return [chess.square_name(m.from_square), chess.square_name(m.to_square)]


def line_frames(board: chess.Board, line_uci, solver_color, solver_col, other_col):
    frames = []
    b = board.copy(stack=False)
    for u in line_uci:
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves:
            break
        san = b.san(m)
        col = solver_col if b.turn == solver_color else other_col
        b.push(m)
        frames.append({"fen": b.fen(), "arrows": [sq(m) + [col]], "last": sq(m),
                       "caption": san})
    return frames


def build_item(m: dict) -> dict:
    t = m["type"]
    before = chess.Board(m["fen"])
    played = chess.Move.from_uci(m["played_uci"])
    me = chess.WHITE if m["my_color"] == "white" else chess.BLACK
    game_id = (m.get("game_url") or "").rstrip("/").rsplit("/", 1)[-1]
    item = {"id": f"{game_id}-{m['ply']}-{t}", "type": t, "type_label": TYPE_LABEL[t],
            "motif": m.get("motif", ""), "move_label": m["move_label"], "orient": m["my_color"],
            "opponent": m.get("opponent", ""), "game_url": m.get("game_url", ""),
            "drop": m["drop"], "frames": []}
    if t == "other_mistake":
        best = [u for u in (m.get("best_line_uci") or [])]
        if not best and m.get("best_uci"):
            best = [m["best_uci"]]
        f0 = {"fen": before.fen(), "arrows": [sq(played) + [RED]], "last": None,
              "caption": f"You played {m['played_san']} (red). Engine's choice: {m.get('best_san')} (green)."}
        if best:
            f0["arrows"].append(sq(chess.Move.from_uci(best[0])) + [GREEN])
        item["frames"] = [f0] + line_frames(before, best, me, GREEN, GREY)
        item["question"] = "other"
        item["summary"] = (f"The engine says {m['played_san']} lost a lot, but the coach found no short tactic "
                           f"for either side, so it skipped this move.")
        return item

    line = m["line_uci"]
    gain = {"mate": f"mate in {m['mate_in']}", "material": f"wins {m['gain']} points of material",
            "pawn_ending": "trades into a won pawn ending", "promotion": "gets the passed pawn through",
            "stalemate_trick": "forces stalemate", "perpetual": "forces a draw by perpetual check"}.get(m["kind"], "")
    if t == "guard_allowed" and not line:      # you stalemated them: nothing to step through
        after = chess.Board(m["fen_after"])
        item["frames"] = [{"fen": before.fen(), "arrows": [sq(played) + [RED]], "last": None,
                           "caption": f"You played {m['played_san']} (red)."},
                          {"fen": after.fen(), "arrows": [], "last": sq(played),
                           "caption": "Stalemate: they have no legal move and aren't in check. Draw."}]
        item["summary"] = (f"Coach says: you were winning, but {m['played_san']} stalemated your opponent "
                           f"and the game was drawn.")
        item["question"] = "flagged"
        return item
    if t == "guard_allowed":
        after = chess.Board(m["fen_after"])
        first = chess.Move.from_uci(line[0])
        f0 = {"fen": before.fen(), "arrows": [sq(played) + [RED]], "last": None,
              "caption": f"You played {m['played_san']} (red)."}
        f1 = {"fen": after.fen(), "arrows": [sq(first) + [ORANGE]], "last": sq(played),
              "caption": f"Now they can play {m['line_san'][0]} (orange)."}
        item["frames"] = [f0, f1] + line_frames(after, line, not me, ORANGE, GREY)
        who = {True: "They found it.", False: "They missed it.", None: "The game ended there."}[m.get("opp_found")]
        item["summary"] = f"Coach says: your {m['played_san']} let them play {' '.join(m['line_san'])}, which {gain}. {who}"
    else:
        first = chess.Move.from_uci(line[0])
        arrows = [sq(first) + [GREEN]]
        if t == "spot_missed":
            arrows.append(sq(played) + [RED])
            cap = f"You played {m['played_san']} (red). Coach's move: {m['line_san'][0]} (green)."
            item["summary"] = f"Coach says: {' '.join(m['line_san'])} {gain}. You played {m['played_san']} instead."
        else:
            cap = f"You found {m['line_san'][0]} (green)."
            item["summary"] = f"Coach says: you found {' '.join(m['line_san'])}, which {gain}."
        item["frames"] = [{"fen": before.fen(), "arrows": arrows, "last": None, "caption": cap}] + \
            line_frames(before, line, me, GREEN, GREY)
    item["question"] = "flagged"
    return item


def stratified(ms, n, rng):
    """Round-robin across motifs (most common first) so every motif gets looked at."""
    by = defaultdict(list)
    for m in ms:
        by[m["motif"]].append(m)
    for v in by.values():
        rng.shuffle(v)
    order = sorted(by, key=lambda k: -len(by[k]))
    out = []
    while len(out) < n and any(by.values()):
        for k in order:
            if by[k] and len(out) < n:
                out.append(by[k].pop())
    return out


ROUND2 = {"Stalemate", "Stalemate trick", "Perpetual check", "Trade into a won pawn ending", "Push the passed pawn",
          "Overloading", "Battery", "Discovered check", "Clearance", "Back-rank weakness", "Mate threat", "Quiet move",
          "Pin (attack the pinned piece)", "Promotion threat", "Unclassified", "Deflection"}


def round2():
    """Only the categories added or renamed after round 1 (at most 3 per category)."""
    d = json.loads((ROOT / "output" / "moments.json").read_text())
    rng = random.Random(SEED)
    by = defaultdict(list)
    for g in d["games"]:
        for m in g["moments"]:
            if m["motif"] in ROUND2:
                by[m["motif"]].append(dict(m))
    pick = []
    for k in sorted(by):
        rng.shuffle(by[k])
        pick += by[k][:3]
    rng.shuffle(pick)
    items = []
    for m in pick:
        it = build_item(m)
        it["id"] = "r2-" + it["id"]
        items.append(it)
    return items


def write_page(items, name, heading):
    pieces = "".join(chess.svg.PIECES.values())
    (ROOT / "eval" / f"{name}.json").write_text(json.dumps(items, indent=1))
    tpl = (ROOT / "eval" / "review_template.html").read_text()
    page = tpl.replace("/*ITEMS*/[]", json.dumps(items).replace("<", "\\u003c")) \
              .replace("<!--PIECES-->", pieces).replace("<h1>Is the coach right?</h1>", f"<h1>{heading}</h1>")
    (ROOT / "eval" / f"{name}.html").write_text(page)
    print(f"{len(items)} items -> eval/{name}.html ({len(page) // 1024} KB)")


def main():
    if "--round2" in sys.argv:
        return write_page(round2(), "review_r2", "Is the coach right? Round 2")
    src = ROOT / "output" / "moments.json"
    d = json.loads(src.read_text())
    rng = random.Random(SEED)
    moments = [dict(m) for g in d["games"] for m in g["moments"]]
    others = [dict(o) for g in d["games"] for o in g.get("others", [])]
    # best line for skipped mistakes comes from pass-1 pv; re-derive uci from san list
    for o in others:
        b = chess.Board(o["fen"])
        ucis = []
        for s in o.get("best_line_san", []):
            try:
                mv = b.parse_san(s)
            except ValueError:
                break
            ucis.append(mv.uci())
            b.push(mv)
        o["best_line_uci"] = ucis
    pick = (stratified([m for m in moments if m["type"] == "spot_missed"], N_MISSED, rng)
            + stratified([m for m in moments if m["type"] == "guard_allowed"], N_ALLOWED, rng)
            + stratified([m for m in moments if m["type"] == "spot_found"], N_FOUND, rng))
    big = [o for o in others if o["drop"] >= 0.4]
    small = [o for o in others if o["drop"] < 0.4]
    rng.shuffle(big)
    rng.shuffle(small)
    pick += big[:N_OTHER_BIG] + small[:N_OTHER_SMALL]
    rng.shuffle(pick)
    items = [build_item(m) for m in pick]
    pieces = "".join(chess.svg.PIECES.values())
    (ROOT / "eval" / "review_items.json").write_text(json.dumps(items, indent=1))
    tpl = (ROOT / "eval" / "review_template.html").read_text()
    page = tpl.replace("/*ITEMS*/[]", json.dumps(items).replace("<", "\\u003c")) \
              .replace("<!--PIECES-->", pieces)
    (ROOT / "eval" / "review.html").write_text(page)
    print(f"{len(items)} items -> eval/review.html ({len(page) // 1024} KB)")


if __name__ == "__main__":
    sys.exit(main())
