#!/usr/bin/env python3
"""Turn the analysis (output/moments.json) into the phone app's data.

Writes app/data/bank.json  - every puzzle from your own games (never retired: you keep practising)
       app/data/stats.json - weekly and monthly numbers, the rating goal, game history
       app/data/lichess.json (only if data/lichess_bank.json exists) - extra puzzles by theme and rating
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
import zlib
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import chess
import chess.engine

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diagnose  # noqa: E402  (cached engine)
import quality  # noqa: E402
import chess.pgn

ROOT = Path(__file__).resolve().parent.parent
APPDATA = ROOT / "app" / "data"
CONFIG = ROOT / "config.json"
DEFAULT_CONFIG = {"user": "", "timezone": "", "cool_off_days": 7, "lichess_per_day": 4, "only_move_gap": 0.3, "goal_rating": 1500, "goal_date": "2026-12-31", "puzzles_per_day": 10,
                  "harder_when": {"spot_rate": 0.70, "allowed_per_game": 0.5}}

TIPS = {
    "Fork (double attack)": "Before you move, look for squares where one enemy piece (often a knight) could hit two of yours at once.",
    "Free piece": "Before you move, check that every one of your pieces is still defended.",
    "Winning capture": "Count attackers and defenders on each of your pieces. One defender against two attackers loses the piece.",
    "Pin": "A piece in front of your king or queen can't safely move. Don't let it become a target.",
    "Pin (attack the pinned piece)": "A pinned piece can't run. Attack it again, often with a pawn.",
    "Skewer": "Big pieces on the same line as another piece are a target for a check or attack along that line.",
    "Discovered attack": "When an enemy piece sits between their long-range piece and your target, ask what happens if it moves.",
    "Discovered check": "Watch enemy pieces standing between their queen, rook or bishop and your king.",
    "Mate in 1": "Before every move, ask: can they give check, and is that check mate?",
    "Mate in 2": "Checks first. Look at every check, even ones that give up material.",
    "Mate in 3": "Checks first. Look at every check, even ones that give up material.",
    "Back-rank weakness": "Give your king a square to breathe (a pawn move like h3) before your back rank gets attacked.",
    "Stalemate": "When you're winning, check after every move that the opponent still has a legal move.",
    "Stalemate trick": "A losing opponent may try to give away pieces to reach stalemate. Leave their king a square.",
    "Perpetual check": "When you're losing, look for checks they can't escape from.",
    "Trade into a won pawn ending": "When you're ahead, trading the last pieces often leaves a pawn ending you win easily.",
    "Push the passed pawn": "Passed pawns must be pushed. Count whether their king can catch it.",
    "Overloading": "A defender with two jobs can't do both. Hit one of them.",
    "Trapped piece": "A piece with no safe squares can be won by simply attacking it.",
    "Deflection": "Force a defender away from what it guards.",
    "Clearance": "Sometimes your own piece is in the way. Move it with a threat.",
    "Mate threat": "A quiet move that threatens mate forces their reply. Use the tempo.",
}
LICHESS_THEMES = {
    "fork": "Fork (double attack)", "hangingPiece": "Free piece", "pin": "Pin", "skewer": "Skewer",
    "discoveredAttack": "Discovered attack", "mateIn1": "Mate in 1", "mateIn2": "Mate in 2", "mateIn3": "Mate in 3",
    "backRankMate": "Back-rank weakness", "trappedPiece": "Trapped piece", "deflection": "Deflection",
    "attraction": "Decoy (attraction)", "capturingDefender": "Removing the defender", "intermezzo": "Zwischenzug (in-between move)",
    "xRayAttack": "X-ray", "doubleCheck": "Double check", "interference": "Interference", "clearance": "Clearance",
    "quietMove": "Quiet move", "promotion": "Promotion", "advancedPawn": "Push the passed pawn", "equality": "Perpetual check",
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG.exists():
        cfg.update(json.loads(CONFIG.read_text()))
    return cfg


def gain_text(m: dict) -> str:
    return {"mate": f"mate in {m.get('mate_in')}", "material": f"wins {m.get('gain')} points of material",
            "pawn_ending": "trades into a won pawn ending", "promotion": "gets the passed pawn through",
            "stalemate_trick": "forces stalemate", "perpetual": "forces a draw by perpetual check"}.get(m["kind"], "")


def reason_kind(reason: str) -> str:
    if reason.startswith("engine prefers"):
        return "not the engine's best move"
    if "nearly as good" in reason or "also win" in reason:
        return "several moves win"
    return reason


def shorten(p: dict, solution: list, engine) -> dict:
    """A shortened line needs a new explanation: the moves, then where that leaves the solver."""
    b = chess.Board(p["fen"])
    solver = b.turn
    san = []
    for u in solution:
        mv = chess.Move.from_uci(u)
        san.append(b.san(mv))
        b.push(mv)
    ev = engine.eval(b, diagnose.DEEP_DEPTH)
    side = "White" if solver == chess.WHITE else "Black"
    if ev.get("mate") is not None and (ev["mate"] > 0) == (solver == chess.WHITE):
        outcome = f"{side} has a forced mate"
    else:
        cp = (ev.get("cp") or 0) * (1 if solver == chess.WHITE else -1)
        outcome = f"{side} is winning (about +{cp / 100:.1f} by the engine's count)" if cp >= 200 else f"{side} is better ({cp / 100:+.1f})"
    tail = p["explain"].split(". ", 1)[1] if ". " in p["explain"] else ""
    return {**p, "solution": solution, "mateAny": p.get("mateAny") and len(solution) == 1,
            "explain": f"{' '.join(san)}: {outcome}.{' ' + tail if tail else ''}"}


def accept_moves(engine, fen: str, best: str) -> list:
    """For stalemate puzzles: every first move that keeps a winning position and doesn't stalemate."""
    if engine is None:
        return [best]
    b = chess.Board(fen)
    out = []
    for info in engine.analyse(b, chess.engine.Limit(depth=12), multipv=min(12, b.legal_moves.count())):
        mv = info["pv"][0]
        bb = b.copy()
        bb.push(mv)
        sc = info["score"].pov(b.turn)
        if not bb.is_stalemate() and (sc.is_mate() and sc.mate() > 0 or (sc.score() or 0) >= 500):
            out.append(mv.uci())
    return out or [best]


def puzzle_from_moment(m: dict, g: dict, pgn_nodes: list, engine) -> dict | None:
    gid = g["url"].rstrip("/").rsplit("/", 1)[-1]
    me = chess.WHITE if g["my_color"] == "white" else chess.BLACK
    side_name = {chess.WHITE: "White", chess.BLACK: "Black"}
    base = {"id": f"own-{gid}-{m['ply']}-{m['type']}", "src": "own", "motif": m["motif"], "orient": g["my_color"],
            "game": {"url": g["url"], "opp": g["opponent"], "ts": g["end_time"],
                     "date": datetime.fromtimestamp(g["end_time"]).strftime("%d %b"),
                     "move": f"{m['move_label']} {m['played_san']}"},
            "tip": TIPS.get(m["motif"], ""), "kind": m["kind"]}
    if m["type"] == "guard_allowed" and m["kind"] == "stalemate":
        best = (m.get("best_uci") or [None])[0]
        if not best:
            return None
        return {**base, "side": "defence", "fen": m["fen"], "solution": [best],
                "accept": accept_moves(engine, m["fen"], best), "pre": None,
                "prompt": "You're winning. Find a move that keeps the win.",
                "trainPrompt": f"{side_name[me]} is winning. Find a move that keeps the win.",
                "explain": f"In the game {m['played_san']} left them no legal move: stalemate, and a won game became a draw.",
                "mateAny": False}
    if not m["line_uci"]:
        return None
    if m["type"] == "guard_allowed":
        opp = not me
        found = {True: "Your opponent found it.", False: "Your opponent missed it.", None: "The game ended there."}[m.get("opp_found")]
        return {**base, "side": "defence", "fen": m["fen_after"], "solution": m["line_uci"],
                "pre": {"uci": m["played_uci"], "san": f"{m['move_label']} {m['played_san']}"},
                "prompt": f"You played {m['move_label']} {m['played_san']}. How does {side_name[opp]} punish it?",
                "trainPrompt": f"{side_name[me]} just played {m['move_label']} {m['played_san']}. How does {side_name[opp]} punish it?",
                "explain": f"{' '.join(m['line_san'])} {gain_text(m)}. {found}",
                "mateAny": m["kind"] == "mate" and len(m["line_uci"]) == 1}
    # attack: your own chance (missed, or found in the game)
    prev = pgn_nodes[m["ply"] - 1] if m["ply"] > 0 else None
    pre = {"uci": prev.move.uci(), "san": prev.parent.board().san(prev.move)} if prev else None
    saving = m["kind"] in ("perpetual", "stalemate_trick")
    prompt = "You're worse here. Find the saving idea." if saving else "Your move. Find the strongest continuation."
    train_prompt = (f"{side_name[me]} is worse here. Find the saving idea." if saving
                    else f"{side_name[me]} to move. Find the strongest continuation.")
    after = ("You found this in the game." if m["type"] == "spot_found"
             else f"In the game you played {m['played_san']}.")
    return {**base, "side": "attack", "fen": m["fen"], "solution": m["line_uci"], "pre": pre,
            "prompt": prompt, "trainPrompt": train_prompt, "explain": f"{' '.join(m['line_san'])} {gain_text(m)}. {after}",
            "mateAny": m["kind"] == "mate" and len(m["line_uci"]) == 1}


def agg(gs: list) -> dict:
    ms = [m for g in gs for m in g["moments"]]
    found = sum(m["type"] == "spot_found" for m in ms)
    missed = sum(m["type"] == "spot_missed" for m in ms)
    allowed = [m for m in ms if m["type"] == "guard_allowed"]
    punished = [m for m in allowed if m.get("opp_found")]
    pc = Counter(m["motif"] for m in punished)
    top = [{"name": k, "count": v, "punished": pc[k]} for k, v in Counter(m["motif"] for m in allowed).most_common(3)]
    res = Counter(g["result"] for g in gs)
    ordered = sorted(gs, key=lambda g: g["end_time"])
    n = len(gs)
    return {"games": n, "W": res["W"], "D": res["D"], "L": res["L"],
            "found": found, "chances": found + missed,
            "spot": round(found / (found + missed), 3) if found + missed else None,
            "allowed": len(allowed), "punished": len(punished),
            "allowedPerGame": round(len(allowed) / n, 2) if n else None,
            "punishedPerGame": round(len(punished) / n, 2) if n else None,
            "stalemates": sum(m["kind"] == "stalemate" for m in ms),
            "ratingStart": ordered[0].get("my_rating") if ordered else None,
            "ratingEnd": ordered[-1].get("my_rating") if ordered else None,
            "top": top}


def build_stats(results: list, cfg: dict) -> dict:
    games = sorted(results, key=lambda g: g["end_time"], reverse=True)
    def day(g):
        return datetime.fromtimestamp(g["end_time"]).date()
    weeks, months = defaultdict(list), defaultdict(list)
    for g in games:
        d = day(g)
        weeks[d - timedelta(days=d.weekday())].append(g)
        months[(d.year, d.month)].append(g)
    today = date.today()
    last = day(games[0]) if games else today
    window = [g for g in games if (last - day(g)).days < 28]
    w8 = [g for g in games if (last - day(g)).days < 56]
    roll = agg(window)
    # pace: rating change per week over the last 28 days of games
    pace = None
    if len(window) >= 2:
        first, latest = window[-1], window[0]
        span = max(1, (day(latest) - day(first)).days) / 7
        pace = round((latest["my_rating"] - first["my_rating"]) / span, 1)
    goal_date = date.fromisoformat(cfg["goal_date"])
    current = games[0]["my_rating"] if games else None
    projected = round(current + pace * max(0, (goal_date - today).days) / 7) if pace is not None and current else None
    hw = cfg["harder_when"]
    harder = (roll["spot"] or 0) >= hw["spot_rate"] and (roll["allowedPerGame"] or 9) <= hw["allowed_per_game"]
    weak = Counter()
    for g in w8:
        for m in g["moments"]:
            if m["type"] == "spot_missed" or (m["type"] == "guard_allowed" and m.get("opp_found")):
                weak[m["motif"]] += 1
    costly = Counter(m["motif"] for g in window for m in g["moments"] if m["type"] == "guard_allowed" and m.get("opp_found"))
    return {
        "user": cfg["user"], "generated": datetime.now().isoformat(timespec="minutes"),
        "goal": {"rating": cfg["goal_rating"], "date": cfg["goal_date"], "current": current,
                 "pacePerWeek": pace, "projected": projected},
        "puzzlesPerDay": cfg["puzzles_per_day"],
        "coolOffDays": cfg["cool_off_days"],
        "lichessPerDay": cfg["lichess_per_day"],
        "targets": {"spot": hw["spot_rate"], "allowedPerGame": hw["allowed_per_game"]},
        "level": {"center": current, "harder": harder, "band": [current - 150 + (200 if harder else 0),
                                                               current + 150 + (200 if harder else 0)] if current else None},
        "weakMotifs": dict(weak.most_common()),
        "weakLichess": lichess_weights(weak),
        "lichessAlias": LICHESS_ALIAS,
        # Where puzzle reports go: the GitHub repo this runs in (set by GitHub Actions), or "repo" in config.json.
        "repo": os.environ.get("GITHUB_REPOSITORY") or cfg.get("repo", ""),
        "costly": [{"name": k, "count": v} for k, v in costly.most_common(3)],
        "rolling4": roll,
        "weeks": [{"start": k.isoformat(), "end": (k + timedelta(days=6)).isoformat(), **agg(v)}
                  for k, v in sorted(weeks.items(), reverse=True)],
        "months": [{"month": f"{y}-{m:02d}", **agg(v)} for (y, m), v in sorted(months.items(), reverse=True)],
        "games": [{
            "url": g["url"], "ts": g["end_time"], "when": datetime.fromtimestamp(g["end_time"]).strftime("%d %b %H:%M"),
            "opp": g["opponent"], "oppRating": g.get("opp_rating"), "myRating": g.get("my_rating"),
            "res": g["result"], "color": g["my_color"],
            "found": sum(m["type"] == "spot_found" for m in g["moments"]),
            "chances": sum(m["type"] in ("spot_found", "spot_missed") for m in g["moments"]),
            "allowed": sum(m["type"] == "guard_allowed" for m in g["moments"]),
            "punished": sum(m["type"] == "guard_allowed" and bool(m.get("opp_found")) for m in g["moments"]),
            "moments": [{"id": f"own-{g['url'].rstrip('/').rsplit('/', 1)[-1]}-{m['ply']}-{m['type']}",
                         "type": m["type"], "motif": m["motif"], "move": f"{m['move_label']} {m['played_san']}",
                         "used": bool(m.get("opp_found")), "ply": m["ply"]}
                        for m in g["moments"]],
        } for g in games],
    }


# Our tactic names that have no Lichess theme of their own, mapped to the closest one.
LICHESS_ALIAS = {"Winning capture": "Free piece", "Pin (attack the pinned piece)": "Pin", "Forcing check": "Mate threat",
                 "Trade into a won pawn ending": "Push the passed pawn", "Stalemate trick": "Perpetual check"}
LICHESS_PER_MOTIF = 60


def lichess_weights(weak: Counter) -> dict:
    out: Counter = Counter()
    for motif, n in weak.items():
        out[LICHESS_ALIAS.get(motif, motif)] += n
    return dict(out.most_common())


def lichess_puzzles(center: int | None) -> list:
    """Lichess puzzles from 150 below to 350 above your rating (covers normal and harder practice)."""
    src = ROOT / "data" / "lichess_bank.json"
    if not src.exists() or not center:
        return []
    lo, hi = center - 150, center + 350
    rows = [r for r in json.loads(src.read_text()) if lo <= r[3] <= hi]
    rows.sort(key=lambda r: zlib.crc32(r[0].encode()))  # stable shuffle, so each tactic gets a spread of ratings
    per = Counter()
    out = []
    for pid, fen, moves, rating, themes in rows:
        motif = next((LICHESS_THEMES[t] for t in LICHESS_THEMES if t in themes.split()), None)
        if not motif or per[motif] >= LICHESS_PER_MOTIF:
            continue
        per[motif] += 1
        b = chess.Board(fen)
        mv = moves.split()
        first = chess.Move.from_uci(mv[0])
        san = b.san(first)
        mover = "White" if b.turn == chess.WHITE else "Black"
        b.push(first)
        out.append({"id": f"li-{pid}", "src": "lichess", "side": "attack", "motif": motif, "rating": rating,
                    "orient": "white" if b.turn == chess.WHITE else "black", "fen": b.fen(), "solution": mv[1:],
                    "pre": {"uci": mv[0], "san": san}, "kind": "lichess",
                    "prompt": f"{mover} just played {san}. Punish it.",
                    "explain": f"Lichess puzzle {pid}, rated {rating}.", "tip": TIPS.get(motif, ""),
                    "mateAny": "mateIn1" in themes.split(), "game": {"url": f"https://lichess.org/training/{pid}"}})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stockfish", help="Stockfish path (used to check stalemate puzzles)")
    args = ap.parse_args()
    cfg = load_config()
    if cfg.get("timezone"):  # weeks and "today" follow your clock, wherever this runs (e.g. GitHub's UTC servers)
        os.environ["TZ"] = cfg["timezone"]
        time.tzset()
    d = json.loads((ROOT / "output" / "moments.json").read_text())
    games_raw = {g["url"]: g for g in json.loads((ROOT / "data" / "games.json").read_text())["games"]}
    engine = diagnose.Engine(diagnose.find_stockfish(args.stockfish), max(1, (os.cpu_count() or 2) - 1)) if args.stockfish else None
    bank, gate_log = [], Counter()
    try:
        for g in d["games"]:
            raw = games_raw.get(g["url"])
            nodes = list(chess.pgn.read_game(io.StringIO(raw["pgn"])).mainline()) if raw else []
            for m in g["moments"]:
                p = puzzle_from_moment(m, g, nodes, engine.eng if engine else None)
                if not p:
                    continue
                if engine and p["kind"] != "stalemate":
                    verdict = quality.gate(engine, p["fen"], p["solution"], first_gap=cfg["only_move_gap"])
                    if not verdict["keep"]:
                        gate_log["dropped"] += 1
                        gate_log["drop: " + reason_kind(verdict["reason"])] += 1
                        continue
                    if verdict["cut_at"] is not None:
                        gate_log["shortened"] += 1
                        p = shorten(p, verdict["solution"], engine)
                    else:
                        gate_log["kept"] += 1
                bank.append(p)
    finally:
        if engine:
            engine.close()
    APPDATA.mkdir(parents=True, exist_ok=True)
    (APPDATA / "bank.json").write_text(json.dumps(bank))
    stats = build_stats(d["games"], cfg)
    stats["quality"] = {"onlyMoveGap": cfg["only_move_gap"], **dict(gate_log)}
    (APPDATA / "stats.json").write_text(json.dumps(stats))
    li = lichess_puzzles(stats["goal"]["current"])
    (APPDATA / "lichess.json").write_text(json.dumps(li))
    sides = Counter(p["side"] for p in bank)
    print(f"App data: {len(bank)} puzzles from your games ({sides['defence']} defence, {sides['attack']} attack), "
          f"{len(li)} Lichess puzzles, {len(d['games'])} games.")
    if gate_log:
        print(f"Quality gate: {gate_log['kept']} kept, {gate_log['shortened']} shortened, {gate_log['dropped']} dropped "
              f"(first-move gap {cfg['only_move_gap']}).")


if __name__ == "__main__":
    sys.exit(main())
