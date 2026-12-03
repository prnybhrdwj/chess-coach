#!/usr/bin/env python3
"""Chess Coach - Phase 0 diagnostic.

Pulls your recent rated rapid games from Chess.com, runs Stockfish over them and
finds the moments where a short tactic was:
  * missed by you      (Spot: you had a tactic and played something else)
  * found by you       (Spot: you had a tactic and played it)
  * allowed by you     (Guard: your move handed your opponent a tactic)

Writes:
  output/report.html   - readable report with boards and arrows (open in a browser)
  output/report.md     - same numbers as plain text
  output/moments.json  - every moment, for the lesson viewer in Phase 1

Engine results are cached in data/engine_cache.sqlite, so re-running with
different thresholds is fast.
"""
from __future__ import annotations

import argparse
import html
import io
import json
import math
import os
import shutil
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import chess
import chess.engine
import chess.pgn
import chess.svg

try:  # Lichess's puzzle tagger (AGPL). Optional: without it, moments are untagged.
    from chess_puzzler.model import Puzzle
    from chess_puzzler.tagger import cook

    TAGGER_OK = True
except Exception as _e:  # pragma: no cover
    TAGGER_OK = False
    TAGGER_ERROR = repr(_e)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from motifs import endgame_idea, line_tags, perpetual, quiet_motif, stalemate_in  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = ROOT / "output"

# ---------------------------------------------------------------------------
# Tunable settings (starting guesses - Phase 0 exists to tune these)
# ---------------------------------------------------------------------------
MISTAKE_DROP = 0.20      # drop in Lichess winning chances (-1..1 scale) that counts as a mistake
CP_LOSS = 120            # ...or this many centipawns lost, when you're already far ahead and chances barely move
CP_DECIDED = 1000        # above this the game is decided; centipawn losses no longer count
FOUND_MAX_DROP = 0.10    # you "found" the tactic if you lost less than this
OPP_GIFT_JUMP = 0.20     # opponent's move improved your chances this much -> look for a tactic
STILL_WINNING = 0.80     # if you're still this far ahead after your move (Win% 90), a missed tactic is not a lesson
ALREADY_LOST = -0.80     # if even your best move leaves you this far behind, skip
MIN_GAIN = 2             # tactic must win at least this much material (pawn = 1, minor = 3 ...)
MAX_QUIET_MOVES = 1      # solver moves that aren't check/capture/promotion; more than this = manoeuvre, not tactic
FOUND_MIN_CP = 200       # a "found" tactic must leave you clearly better (Lichess's bar for advantage puzzles)
MAX_SOLVER_MOVES = 3     # key move + up to 2 more of your moves (5 plies) / mate in <= 3
TIME_TROUBLE_SECS = 60   # flag moments played with less than this on your clock
WINNING = 0.50           # winning chances that count as "you were winning" (for stalemate checks)

FAST_DEPTH = 12          # pass 1: every position
DEEP_DEPTH = 18          # pass 2: only candidate positions
WC_K = -0.00368208       # Lichess win-chance constant

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

# Lichess theme -> coach motif, in priority order (first match becomes the lesson's motif)
MOTIFS = [
    ("backRankMate", "Back-rank weakness"),
    ("smotheredMate", "Smothered mate"),
    ("doubleCheck", "Double check"),
    ("discoveredCheck", "Discovered check"),
    ("mateIn1", "Mate in 1"),
    ("mateIn2", "Mate in 2"),
    ("mateIn3", "Mate in 3"),
    ("fork", "Fork (double attack)"),
    ("discoveredAttack", "Discovered attack"),
    ("skewer", "Skewer"),
    ("pin", "Pin"),
    ("xRayAttack", "X-ray"),
    ("overloading", "Overloading"),
    ("capturingDefender", "Removing the defender"),
    ("deflection", "Deflection"),
    ("attraction", "Decoy (attraction)"),
    ("interference", "Interference"),
    ("clearance", "Clearance"),
    ("intermezzo", "Zwischenzug (in-between move)"),
    ("trappedPiece", "Trapped piece"),
    ("underPromotion", "Underpromotion"),
    ("promotion", "Promotion"),
    ("battery", "Battery"),
    ("hangingPiece", "Free piece"),
    ("advancedPawn", "Pawn breakthrough"),
]


# ---------------------------------------------------------------------------
# Chess.com fetch
# ---------------------------------------------------------------------------
def fetch_games(user: str, backfill: int = 100, refresh: bool = False, offline: bool = False) -> List[dict]:
    """All cached rated standard rapid games, newest first, after merging in any new ones.

    First run: download months until at least `backfill` games. Later runs (nightly): only re-download
    the months from the newest cached game onwards. Cached in data/games.json; nothing is ever dropped."""
    cache = DATA / "games.json"
    cached: List[dict] = []
    if cache.exists() and not refresh:
        c = json.loads(cache.read_text())
        if c.get("user", "").lower() == user.lower():
            cached = c["games"]
    if offline:
        if not cached:
            sys.exit("No cached games yet; run once with internet.")
        print(f"Offline: using {len(cached)} cached games.")
        return sorted(cached, key=lambda g: g.get("end_time", 0), reverse=True)

    import requests  # only needed when fetching

    s = requests.Session()
    s.headers["User-Agent"] = f"chess-coach/0.1 (+https://github.com/prnybhrdwj/chess-coach; username: {user})"

    class Unreachable(Exception):
        pass

    def get(url: str) -> dict:
        for attempt in range(4):  # Chess.com asks for serial requests; back off on 429
            try:
                r = s.get(url, timeout=30)
            except requests.RequestException as e:
                # The nightly job often starts the moment the Mac wakes, before Wi-Fi is back. Wait a little.
                if attempt < 3:
                    time.sleep(20)
                    continue
                raise Unreachable(e.__class__.__name__)
            if r.status_code == 429:
                print("  Chess.com rate limit hit, waiting 60s...")
                time.sleep(60)
                continue
            if r.status_code == 404:
                sys.exit(f"Chess.com says user '{user}' was not found ({url}).")
            if r.status_code == 403:  # Chess.com sits behind Cloudflare, which blocks some networks
                raise Unreachable("HTTP 403: Chess.com refused requests from this network")
            if r.status_code >= 500:
                if attempt < 3:
                    time.sleep(20)
                    continue
                raise Unreachable(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r.json()
        sys.exit("Chess.com kept rate-limiting; try again in a few minutes.")

    print(f"Checking Chess.com for new games ({user})...")
    newest = max((g.get("end_time", 0) for g in cached), default=0)
    since = datetime.fromtimestamp(newest, tz=timezone.utc).strftime("%Y/%m") if newest else None
    by_url = {g["url"]: g for g in cached}
    added = 0
    try:
        archives = get(f"https://api.chess.com/pub/player/{user.lower()}/games/archives").get("archives", [])
        for url in reversed(archives):  # newest month first
            ym = "/".join(url.rstrip("/").split("/")[-2:])
            if since and ym < since:
                break
            month = get(url).get("games", [])
            for g in month:
                if g.get("time_class") == "rapid" and g.get("rules") == "chess" and g.get("rated") and g.get("pgn") \
                        and g.get("url") not in by_url:
                    by_url[g["url"]] = g
                    added += 1
            if not since and len(by_url) >= backfill:
                break
    except Unreachable as e:
        if not cached:
            sys.exit(f"Couldn't reach Chess.com ({e}). Check your internet connection and re-run.")
        # Don't save a partial fetch: a missing older month would never be re-checked.
        print(f"  Couldn't reach Chess.com ({e}); using the {len(cached)} cached games. New games come next run.")
        return sorted(cached, key=lambda g: g.get("end_time", 0), reverse=True)
    games = sorted(by_url.values(), key=lambda g: g.get("end_time", 0), reverse=True)
    DATA.mkdir(exist_ok=True)
    cache.write_text(json.dumps({"user": user, "games": games}))
    print(f"  {added} new games; {len(games)} in total.")
    return games


# ---------------------------------------------------------------------------
# Engine with a persistent cache
# ---------------------------------------------------------------------------
class Engine:
    def __init__(self, path: str, threads: int, hash_mb: int = 256):
        self.eng = chess.engine.SimpleEngine.popen_uci(path)
        self.eng.configure({"Threads": threads, "Hash": hash_mb})
        DATA.mkdir(exist_ok=True)
        self.db = sqlite3.connect(DATA / "engine_cache.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, val TEXT)")
        self.calls = 0

    def eval(self, board: chess.Board, depth: int) -> dict:
        """{'cp': int|None, 'mate': int|None (white's view), 'pv': [uci,...]}."""
        if board.is_checkmate():
            return {"cp": -100000 if board.turn == chess.WHITE else 100000, "mate": None, "pv": []}
        if board.is_game_over(claim_draw=False):
            return {"cp": 0, "mate": None, "pv": []}
        key = f"d{depth}|{board.fen()}"
        row = self.db.execute("SELECT val FROM cache WHERE key=?", (key,)).fetchone()
        if row:
            return json.loads(row[0])
        info = self.eng.analyse(board, chess.engine.Limit(depth=depth))
        score = info["score"].white()
        val = {"cp": score.score(), "mate": score.mate(), "pv": [m.uci() for m in info.get("pv", [])]}
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, json.dumps(val)))
        self.calls += 1
        if self.calls % 50 == 0:
            self.db.commit()
        return val

    def pair(self, board: chess.Board, depth: int) -> list:
        """The two best moves for the side to move: [{'uci', 'cp', 'mate'}] from the mover's view (cached)."""
        key = f"p{depth}|{board.fen()}"
        row = self.db.execute("SELECT val FROM cache WHERE key=?", (key,)).fetchone()
        if row:
            return json.loads(row[0])
        out = []
        if not board.is_game_over(claim_draw=False):
            for info in self.eng.analyse(board, chess.engine.Limit(depth=depth), multipv=2):
                if not info.get("pv"):
                    continue
                sc = info["score"].pov(board.turn)
                out.append({"uci": info["pv"][0].uci(), "cp": sc.score(), "mate": sc.mate()})
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, json.dumps(out)))
        self.calls += 1
        if self.calls % 50 == 0:
            self.db.commit()
        return out

    def close(self) -> None:
        self.db.commit()
        self.db.close()
        self.eng.quit()


def wc(ev: dict, color: chess.Color) -> float:
    """Lichess winning chances in [-1, 1] for `color`."""
    if ev.get("mate") is not None:
        w = 1.0 if ev["mate"] > 0 else -1.0
    else:
        w = 2 / (1 + math.exp(WC_K * ev["cp"])) - 1
    return w if color == chess.WHITE else -w


def cp_for(ev: dict, color: chess.Color) -> int:
    if ev.get("mate") is not None:
        v = 10000 if ev["mate"] > 0 else -10000
    else:
        v = max(-10000, min(10000, ev["cp"]))
    return v if color == chess.WHITE else -v


def is_mistake(ev_best: dict, ev_after: dict, color: chess.Color) -> bool:
    """Big drop in winning chances, or a clear material-sized loss while the game is still open."""
    if wc(ev_best, color) - wc(ev_after, color) >= MISTAKE_DROP:
        return True
    best = cp_for(ev_best, color)
    return abs(best) <= CP_DECIDED and best - cp_for(ev_after, color) >= CP_LOSS


def material_diff(board: chess.Board, side: chess.Color) -> int:
    def count(c: chess.Color) -> int:
        return sum(len(board.pieces(pt, c)) * v for pt, v in VALUES.items())

    return count(side) - count(not side)


# ---------------------------------------------------------------------------
# Tactic detection
# ---------------------------------------------------------------------------
def tactic_line(engine: Engine, board: chess.Board, solver: chess.Color,
                before_trigger: Optional[chess.Board] = None,
                trigger: Optional[chess.Move] = None) -> Optional[dict]:
    """Does `solver` (to move) have a short forcing tactic here? Returns the line or None.

    `trigger` is the move that led to this position (from `before_trigger`). If the
    tactic starts by capturing on the trigger's square, it's (at least partly) a
    recapture, so material is counted from before the trigger: taking back a piece
    is not a tactic, but winning more than you lost is.
    """
    ev = engine.eval(board, DEEP_DEPTH)
    pv = [chess.Move.from_uci(u) for u in ev["pv"]]
    if not pv:
        return None
    mate = ev.get("mate")
    result_cp = 100000 if mate is not None and (mate > 0) == (solver == chess.WHITE) else (
        -100000 if mate is not None else (ev["cp"] if solver == chess.WHITE else -ev["cp"]))
    if mate is not None:
        mate_for_solver = mate if solver == chess.WHITE else -mate
        if 0 < mate_for_solver <= MAX_SOLVER_MOVES:
            return {"kind": "mate", "mate_in": mate_for_solver, "gain": None,
                    "line": pv[: 2 * mate_for_solver - 1], "ev": ev, "result_cp": result_cp}
    max_plies = 2 * MAX_SOLVER_MOVES - 1
    b = board.copy(stack=False)
    start = material_diff(b, solver)
    if trigger is not None and before_trigger is not None and pv[0].to_square == trigger.to_square:
        start = material_diff(before_trigger, solver)
    best_gain, best_k = None, 0
    quiet = 0
    for k, mv in enumerate(pv[: max_plies + 1], start=1):
        if mv not in b.legal_moves:
            break
        if b.turn == solver and not (b.is_capture(mv) or b.gives_check(mv) or mv.promotion):
            quiet += 1
            if quiet > MAX_QUIET_MOVES:
                break
        b.push(mv)
        if k > max_plies:
            break
        nxt = pv[k] if k < len(pv) else None
        settled = nxt is None or not b.is_capture(nxt)  # don't count material mid-exchange
        if settled:
            gain = material_diff(b, solver) - start
            if best_gain is None or gain > best_gain:
                best_gain, best_k = gain, k
    if best_gain is not None and best_gain >= MIN_GAIN:
        return {"kind": "material", "mate_in": None, "gain": best_gain, "line": pv[:best_k], "ev": ev,
                "result_cp": result_cp}
    return None


def tag_tactic(before_trigger: chess.Board, trigger: chess.Move, solution: List[chess.Move],
               solver: chess.Color, ev: dict) -> List[str]:
    """Run Lichess's puzzle tagger. Puzzle = opponent's move (trigger) + solver's line."""
    if not TAGGER_OK or not solution:
        return []
    if len(solution) % 2 == 0:  # Lichess puzzles end on the solver's move
        solution = solution[:-1]
    game = chess.pgn.Game()
    game.setup(before_trigger)
    node = game.add_main_variation(trigger)
    for m in solution:
        node = node.add_main_variation(m)
    if ev.get("mate") is not None:
        cp = 999999999
    else:
        cp = ev["cp"] if solver == chess.WHITE else -ev["cp"]
    try:
        pz = Puzzle(fen=before_trigger.fen(), moves=[trigger] + solution, cp=cp, pov=solver, node=game)
        return cook(pz)
    except Exception:
        return []


WEAK_TAGS = {"battery", "hangingPiece", "advancedPawn", "promotion"}
KIND_MOTIF = {"stalemate": "Stalemate", "stalemate_trick": "Stalemate trick", "perpetual": "Perpetual check",
              "pawn_ending": "Trade into a won pawn ending", "promotion": "Push the passed pawn"}


def primary_motif(tags: List[str], tactic: dict, board: chess.Board, threat=None) -> str:
    if tactic["kind"] in KIND_MOTIF:
        return KIND_MOTIF[tactic["kind"]]
    first = tactic["line"][0]
    quiet = not (board.is_capture(first) or board.gives_check(first) or first.promotion)
    for key, label in MOTIFS:
        if key in tags:
            if quiet and key in WEAK_TAGS:
                break        # a quiet key move is the idea; name what it does instead
            return label
    if tactic["kind"] == "mate":
        return f"Mate in {tactic['mate_in']}"
    first = tactic["line"][0]
    if board.is_capture(first):
        return "Winning capture"   # takes something that isn't defended enough
    if board.gives_check(first):
        return "Forcing check"
    return quiet_motif(board, tactic["line"], threat)


def san_line(board: chess.Board, moves: List[chess.Move]) -> List[str]:
    b = board.copy(stack=False)
    out = []
    for m in moves:
        out.append(b.san(m))
        b.push(m)
    return out


def move_label(board: chess.Board) -> str:
    n = board.fullmove_number
    return f"{n}." if board.turn == chess.WHITE else f"{n}..."


def my_result(g: dict, me: str) -> str:
    r = g[me]["result"]
    if r == "win":
        return "W"
    if r in ("agreed", "repetition", "stalemate", "insufficient", "50move", "timevsinsufficient"):
        return "D"
    return "L"


def find_idea(engine: Engine, board: chess.Board, solver: chess.Color, ev: dict,
              before_trigger: Optional[chess.Board], trigger: Optional[chess.Move]) -> Optional[dict]:
    """Short tactic first; otherwise a winning pawn-ending trade or passed-pawn run."""
    t = tactic_line(engine, board, solver, before_trigger, trigger)
    if t:
        return t
    pv = [chess.Move.from_uci(u) for u in ev["pv"]]
    rc = 100000 if ev.get("mate") is not None and (ev["mate"] > 0) == (solver == chess.WHITE) else (
        -100000 if ev.get("mate") is not None else (ev["cp"] if solver == chess.WHITE else -ev["cp"]))
    e = endgame_idea(board, pv, solver, rc)
    if e:
        return {**e, "mate_in": None, "gain": None, "ev": ev, "result_cp": rc}
    return None


def threat_finder(engine: Engine):
    """What would the side that just moved do if it could move again? (null-move search)"""
    def threat(b_after: chess.Board):
        nb = b_after.copy(stack=False)
        nb.push(chess.Move.null())
        if nb.is_check() or not any(nb.legal_moves):
            return None, None
        ev = engine.eval(nb, 14)
        mate = ev.get("mate")
        mate = (mate if nb.turn == chess.WHITE else -mate) if mate is not None else None
        best = chess.Move.from_uci(ev["pv"][0]) if ev["pv"] else None
        return mate, best
    return threat


def analyse_game(engine: Engine, g: dict, user: str) -> dict:
    threat = threat_finder(engine)
    game = chess.pgn.read_game(io.StringIO(g["pgn"]))
    me = "white" if g["white"]["username"].lower() == user.lower() else "black"
    my_color = chess.WHITE if me == "white" else chess.BLACK
    opp_color = not my_color
    nodes = list(game.mainline())
    boards = [game.board()] + [nd.board() for nd in nodes]
    evals = [engine.eval(b, FAST_DEPTH) for b in boards]  # pass 1: every position

    moments: List[dict] = []
    others: List[dict] = []
    last_missed_first = None
    for i, nd in enumerate(nodes):
        before = boards[i]
        if before.turn != my_color:
            continue
        after = boards[i + 1]
        fast_drop = wc(evals[i], my_color) - wc(evals[i + 1], my_color)
        gift = wc(evals[i], my_color) - (wc(evals[i - 1], my_color) if i > 0 else 0.0)
        stalemated = after.is_stalemate()
        fast_mistake = is_mistake(evals[i], evals[i + 1], my_color)
        if not (fast_mistake or gift >= OPP_GIFT_JUMP or stalemated):
            continue

        # pass 2: confirm at full depth before calling anything a mistake
        dv_before, dv_after = engine.eval(before, DEEP_DEPTH), engine.eval(after, DEEP_DEPTH)
        wc_best, wc_after = wc(dv_before, my_color), wc(dv_after, my_color)
        drop = wc_best - wc_after
        mistake = is_mistake(dv_before, dv_after, my_color)
        if wc_best <= ALREADY_LOST:
            continue
        clock = nd.clock()
        base = {
            "game_url": g.get("url"), "end_time": g.get("end_time"), "my_color": me,
            "opponent": g["black" if me == "white" else "white"]["username"],
            "ply": i, "move_label": move_label(before),
            "played_uci": nd.move.uci(), "played_san": before.san(nd.move),
            "wc_best": round(wc_best, 3), "wc_after": round(wc_after, 3), "drop": round(drop, 3),
            "fast_drop": round(fast_drop, 3),
            "clock_secs": clock, "time_trouble": clock is not None and clock < TIME_TROUBLE_SECS,
        }
        flagged = False

        # --- Stalemate: you stalemated a won position ------------------------------
        if stalemated and wc_best >= WINNING:
            moments.append({**base, "type": "guard_allowed", "fen": before.fen(), "fen_after": after.fen(),
                            "line_uci": [], "line_san": [], "kind": "stalemate", "gain": None, "mate_in": None,
                            "best_uci": dv_before["pv"][:5],
                            "tags": [], "motif": "Stalemate", "opp_found": None, "opp_reply_san": None})
            flagged = True

        # --- Spot: did I have a tactic (or a winning endgame idea) here? ---------------
        if mistake or gift >= OPP_GIFT_JUMP:
            t = find_idea(engine, before, my_color, dv_before,
                          boards[i - 1] if i > 0 else None, nodes[i - 1].move if i > 0 else None)
            if not t and abs(wc_best) < 0.15 and wc_after <= -0.4:   # you had a drawing resource in a lost position
                pv = [chess.Move.from_uci(u) for u in dv_before["pv"]]
                k = stalemate_in(before, pv)
                if k:
                    t = {"kind": "stalemate_trick", "line": pv[:k], "gain": None, "mate_in": None, "ev": dv_before, "result_cp": 0}
                elif perpetual(before, pv):
                    t = {"kind": "perpetual", "line": pv[:6], "gain": None, "mate_in": None, "ev": dv_before, "result_cp": 0}
                if t:   # a save is "found" if you kept the draw, regardless of the +200cp bar
                    t["result_cp"] = FOUND_MIN_CP
            if t:
                if drop < FOUND_MAX_DROP:
                    outcome = "spot_found" if t["result_cp"] >= FOUND_MIN_CP else None
                elif mistake and wc_after < STILL_WINNING:
                    outcome = "spot_missed"
                else:
                    outcome = None
                first = t["line"][0].uci()
                if outcome == "spot_missed" and last_missed_first == first:
                    outcome = None  # same idea still on the board from your previous move; count once
                    flagged = True  # ...but it is explained, so it's not an "other mistake"
                if outcome:
                    tags = (tag_tactic(boards[i - 1], nodes[i - 1].move, t["line"], my_color, t["ev"])
                            if i > 0 and t["kind"] in ("mate", "material") else [])
                    if t["kind"] in ("mate", "material"):
                        tags = sorted(set(tags) | set(line_tags(before, t["line"])))
                    moments.append({
                        **base, "type": outcome, "fen": before.fen(),
                        "line_uci": [m.uci() for m in t["line"]], "line_san": san_line(before, t["line"]),
                        "kind": t["kind"], "gain": t["gain"], "mate_in": t["mate_in"],
                        "tags": tags, "motif": primary_motif(tags, t, before, threat),
                    })
                    flagged = True
                    last_missed_first = first if outcome == "spot_missed" else None

        # --- Guard: did my move hand the opponent a tactic, a stalemate or a won ending? ---
        if not stalemated and mistake:
            t = find_idea(engine, after, opp_color, dv_after, before, nd.move)
            if not t and wc_best >= WINNING:
                pv = [chess.Move.from_uci(u) for u in dv_after["pv"]]
                k = stalemate_in(after, pv)
                if k:
                    t = {"kind": "stalemate_trick", "line": pv[:k], "gain": None, "mate_in": None,
                         "ev": dv_after, "result_cp": 0}
                elif abs(wc_after) < 0.15 and perpetual(after, pv):
                    t = {"kind": "perpetual", "line": pv[:6], "gain": None, "mate_in": None,
                         "ev": dv_after, "result_cp": 0}
            if t:
                if i + 1 < len(nodes):
                    opp_found = wc(evals[i + 2], opp_color) >= wc(evals[i + 1], opp_color) - FOUND_MAX_DROP
                    opp_reply = after.san(nodes[i + 1].move)
                else:
                    opp_found, opp_reply = None, None  # game ended (resign / timeout)
                tags = tag_tactic(before, nd.move, t["line"], opp_color, t["ev"]) if t["kind"] in ("mate", "material") else []
                if t["kind"] in ("mate", "material"):
                    tags = sorted(set(tags) | set(line_tags(after, t["line"])))
                moments.append({
                    **base, "type": "guard_allowed", "fen": before.fen(), "fen_after": after.fen(),
                    "line_uci": [m.uci() for m in t["line"]], "line_san": san_line(after, t["line"]),
                    "kind": t["kind"], "gain": t["gain"], "mate_in": t["mate_in"],
                    "tags": tags, "motif": primary_motif(tags, t, after, threat),
                    "opp_found": opp_found, "opp_reply_san": opp_reply,
                })
                flagged = True

        if mistake and not flagged:
            pv = [chess.Move.from_uci(u) for u in dv_before["pv"][:6]]
            others.append({**base, "type": "other_mistake", "fen": before.fen(),
                           "best_uci": pv[0].uci() if pv else None,
                           "best_san": before.san(pv[0]) if pv else None,
                           "best_line_uci": [m.uci() for m in pv], "best_line_san": san_line(before, pv)})

    return {
        "url": g.get("url"), "end_time": g.get("end_time"), "my_color": me,
        "opponent": g["black" if me == "white" else "white"]["username"],
        "my_rating": g[me].get("rating"), "opp_rating": g["black" if me == "white" else "white"].get("rating"),
        "result": my_result(g, me), "plies": len(nodes),
        "other_mistakes": len(others), "moments": moments, "others": others,
    }


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def board_svg(m: dict, size: int = 300) -> str:
    """Lesson preview: green = best move, red = what was played, orange = opponent's punishment."""
    orient = chess.WHITE if m["my_color"] == "white" else chess.BLACK
    played = chess.Move.from_uci(m["played_uci"])
    first = chess.Move.from_uci(m["line_uci"][0]) if m["line_uci"] else None
    if m["type"] == "guard_allowed":
        board = chess.Board(m["fen_after"])
        arrows = [chess.svg.Arrow(played.from_square, played.to_square, color="#d6453d")]
        if first:
            arrows.append(chess.svg.Arrow(first.from_square, first.to_square, color="#f0a020"))
        lastmove = played
    else:
        board = chess.Board(m["fen"])
        arrows = [chess.svg.Arrow(first.from_square, first.to_square, color="#3a9a3a")]
        if m["type"] == "spot_missed":
            arrows.append(chess.svg.Arrow(played.from_square, played.to_square, color="#d6453d"))
        lastmove = None
    return chess.svg.board(board, orientation=orient, arrows=arrows, size=size, lastmove=lastmove)


def describe(m: dict) -> str:
    line = " ".join(m["line_san"])
    if m["kind"] == "stalemate":
        return f"Your {m['played_san']} stalemated your opponent: a won position became a draw."
    win = {"mate": f"mate in {m['mate_in']}", "material": f"+{m['gain']} material",
           "pawn_ending": "trades into a won pawn ending", "promotion": "the passed pawn promotes",
           "stalemate_trick": "it forces stalemate", "perpetual": "it forces a draw by perpetual check"}[m["kind"]]
    if m["type"] == "spot_missed":
        return f"You played {m['played_san']}; {line} wins ({win})."
    if m["type"] == "spot_found":
        return f"You found {m['played_san']} ({win})."
    who = {True: "Opponent found it", False: "Opponent missed it", None: "Game ended there"}[m["opp_found"]]
    return f"Your {m['played_san']} allowed {line} ({win}). {who}."


TYPE_LABEL = {"spot_missed": "Missed tactic", "spot_found": "Found tactic", "guard_allowed": "Allowed tactic"}


def build_report(results: List[dict], user: str, settings: dict) -> None:
    OUT.mkdir(exist_ok=True)
    allm = [dict(m, game_result=r["result"]) for r in results for m in r["moments"]]
    n = len(results)
    rec = Counter(r["result"] for r in results)
    missed = [m for m in allm if m["type"] == "spot_missed"]
    found = [m for m in allm if m["type"] == "spot_found"]
    allowed = [m for m in allm if m["type"] == "guard_allowed"]
    punished = [m for m in allowed if m["opp_found"]]
    escaped = [m for m in allowed if m["opp_found"] is False]
    other = sum(r["other_mistakes"] for r in results)
    losses = [r for r in results if r["result"] == "L"]
    losses_punished = sum(1 for r in losses if any(m["type"] == "guard_allowed" and m["opp_found"] for m in r["moments"]))
    ratings = [r["my_rating"] for r in results if r.get("my_rating")]
    dates = [r["end_time"] for r in results if r.get("end_time")]

    def d(ts):
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d %b %Y") if ts else "?"

    by = defaultdict(lambda: Counter())
    for m in allm:
        by[m["motif"]][m["type"]] += 1
        if m["type"] == "guard_allowed" and m["opp_found"]:
            by[m["motif"]]["punished"] += 1
    motif_rows = []
    for motif, c in sorted(by.items(), key=lambda kv: -(kv[1]["spot_missed"] + kv[1]["guard_allowed"])):
        chances = c["spot_found"] + c["spot_missed"]
        rate = f"{round(100 * c['spot_found'] / chances)}%" if chances >= 5 else (f"{c['spot_found']}/{chances}" if chances else "-")
        motif_rows.append([motif, c["spot_found"], c["spot_missed"], rate,
                           c["guard_allowed"], c["punished"], round(10 * c["guard_allowed"] / max(n, 1), 1)])

    blocks: List[tuple] = []
    blocks.append(("h1", f"Chess Coach diagnostic: {user}"))
    blocks.append(("p", f"{n} rated rapid games, {d(min(dates) if dates else None)} to {d(max(dates) if dates else None)}. "
                        f"Record: {rec['W']}W / {rec['D']}D / {rec['L']}L. "
                        + (f"Rating in this period: {min(ratings)}-{max(ratings)}." if ratings else "")))
    blocks.append(("h2", "Headline"))
    blocks.append(("ul", [
        f"Tactics you missed: {len(missed)} ({len(missed) / max(n, 1):.1f} per game). Tactics you found: {len(found)}. "
        f"Spot rate: {round(100 * len(found) / max(len(found) + len(missed), 1))}%.",
        f"Tactics you handed your opponent: {len(allowed)} ({len(allowed) / max(n, 1):.1f} per game). "
        f"They punished {len(punished)}; you got away with {len(escaped)}.",
        f"Of your {len(losses)} losses, {losses_punished} included at least one tactic you allowed and your opponent found.",
        f"Won positions thrown away by stalemate: {sum(1 for m in allm if m['kind'] in ('stalemate', 'stalemate_trick'))}.",
        f"Other mistakes (big drops with no short tactic either way): {other}. These are out of scope for the coach.",
        f"Moments played with under {TIME_TROUBLE_SECS}s on your clock: {sum(1 for m in allm if m['time_trouble'] and m['type'] != 'spot_found')}.",
    ]))
    blocks.append(("h2", "By motif"))
    blocks.append(("p", "Spot rate shows as a % once you've had 5+ chances. 'Allowed / 10 games' is your Guard score: lower is better."))
    blocks.append(("table", ["Motif", "Found", "Missed", "Spot rate", "Allowed", "Punished", "Allowed / 10 games"], motif_rows))

    top = sorted([m for m in allm if m["type"] != "spot_found"], key=lambda m: -abs(m["drop"]))[:20]
    blocks.append(("h2", "20 most costly moments"))
    blocks.append(("moments", top))

    recent = sorted(results, key=lambda r: -(r.get("end_time") or 0))[:10]
    blocks.append(("h2", "Hand-check: your 10 most recent games"))
    blocks.append(("p", "Open each game on Chess.com, go to the listed move and ask: is this really a tactic I missed or "
                        "allowed? Is anything obvious missing? Tell Claude what's wrong and the thresholds get tuned."))
    items = []
    for r in recent:
        ms = [m for m in r["moments"] if m["type"] != "spot_found"]
        head = f"{d(r['end_time'])} vs {r['opponent']} ({r['result']}, you were {r['my_color']}) - {r['url']}"
        lines = [f"{m['move_label']} {TYPE_LABEL[m['type']]} - {m['motif']}: {describe(m)}" for m in ms] or ["No tactical moments flagged."]
        items.append((head, lines))
    blocks.append(("checklist", items))
    blocks.append(("h2", "Settings used"))
    blocks.append(("p", ", ".join(f"{k}={v}" for k, v in settings.items())
                   + ("" if TAGGER_OK else f". Motif tagger failed to load: {TAGGER_ERROR}")))

    (OUT / "report.md").write_text(render_md(blocks))
    (OUT / "report.html").write_text(render_html(blocks))
    (OUT / "moments.json").write_text(json.dumps({"user": user, "settings": settings, "games": results}, indent=1))


def render_md(blocks: List[tuple]) -> str:
    out = []
    for b in blocks:
        if b[0] == "h1":
            out.append(f"# {b[1]}\n")
        elif b[0] == "h2":
            out.append(f"\n## {b[1]}\n")
        elif b[0] == "p":
            out.append(b[1] + "\n")
        elif b[0] == "ul":
            out += [f"- {x}" for x in b[1]]
        elif b[0] == "table":
            out.append("| " + " | ".join(b[1]) + " |")
            out.append("|" + "---|" * len(b[1]))
            out += ["| " + " | ".join(str(c) for c in row) + " |" for row in b[2]]
        elif b[0] == "moments":
            for m in b[1]:
                out.append(f"- {m['move_label']} {TYPE_LABEL[m['type']]} - {m['motif']} (vs {m['opponent']}, "
                           f"drop {m['drop']:.2f}): {describe(m)} {m['game_url']}")
        elif b[0] == "checklist":
            for head, lines in b[1]:
                out.append(f"\n- [ ] {head}")
                out += [f"    - {x}" for x in lines]
    return "\n".join(out) + "\n"


def render_html(blocks: List[tuple]) -> str:
    e = html.escape
    css = ("body{font:15px/1.5 -apple-system,Segoe UI,sans-serif;max-width:980px;margin:24px auto;padding:0 16px;color:#222}"
           "table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #ddd;padding:4px 10px;text-align:left}"
           "th{background:#f4f4f4}.grid{display:flex;flex-wrap:wrap;gap:18px}.card{width:300px}"
           ".card p{margin:4px 0;font-size:13px}.tag{font-size:12px;color:#666}a{color:#2a6fb0}"
           ".missed{color:#c0392b}.allowed{color:#d35400}h2{margin-top:32px}")
    out = [f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
           f"<title>Chess Coach diagnostic</title><style>{css}</style>"]
    for b in blocks:
        if b[0] in ("h1", "h2"):
            out.append(f"<{b[0]}>{e(b[1])}</{b[0]}>")
        elif b[0] == "p":
            out.append(f"<p>{e(b[1])}</p>")
        elif b[0] == "ul":
            out.append("<ul>" + "".join(f"<li>{e(x)}</li>" for x in b[1]) + "</ul>")
        elif b[0] == "table":
            out.append("<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in b[1]) + "</tr>"
                       + "".join("<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in row) + "</tr>" for row in b[2])
                       + "</table>")
        elif b[0] == "moments":
            out.append("<div class=grid>")
            for m in b[1]:
                cls = "missed" if m["type"] == "spot_missed" else "allowed"
                out.append(
                    f"<div class=card>{board_svg(m)}<p class={cls}><b>{e(m['move_label'])} {e(TYPE_LABEL[m['type']])}: "
                    f"{e(m['motif'])}</b></p><p>{e(describe(m))}</p><p class=tag>vs {e(m['opponent'])} &middot; "
                    f"<a href='{e(m['game_url'] or '')}'>open game</a>"
                    + (" &middot; time trouble" if m["time_trouble"] else "") + "</p></div>")
            out.append("</div><p class=tag>Arrows: green = best move, red = what you played, "
                       "orange = how your opponent could punish it.</p>")
        elif b[0] == "checklist":
            for head, lines in b[1]:
                out.append(f"<p><input type=checkbox> <b>{e(head)}</b></p><ul>"
                           + "".join(f"<li>{e(x)}</li>" for x in lines) + "</ul>")
    return "\n".join(out)


# ---------------------------------------------------------------------------
def find_stockfish(arg: Optional[str]) -> str:
    for c in [arg, os.environ.get("STOCKFISH"), shutil.which("stockfish")]:
        if c and Path(c).exists():
            return c
    sys.exit("Stockfish not found. Run ./run.sh (it downloads it) or pass --stockfish /path/to/stockfish.")


def default_user() -> str:
    cfg = Path(__file__).resolve().parent.parent / "config.json"
    try:
        return json.loads(cfg.read_text()).get("user", "")
    except (OSError, ValueError):
        return ""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", default=default_user(), help="Chess.com username (default: \"user\" in config.json)")
    ap.add_argument("--games", type=int, default=0, help="analyse only the newest N games (0 = all)")
    ap.add_argument("--offline", action="store_true", help="don't contact Chess.com; use cached games")
    ap.add_argument("--refresh", action="store_true", help="re-download games from Chess.com")
    ap.add_argument("--stockfish", help="path to the Stockfish binary")
    ap.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--games-file", help="analyse games from a local Chess.com-style JSON file instead of fetching")
    args = ap.parse_args()
    if not args.user and not args.games_file:
        sys.exit("Set your Chess.com username in config.json, or pass --user.")

    if args.games_file:
        games = json.loads(Path(args.games_file).read_text())["games"]
    else:
        games = fetch_games(args.user, refresh=args.refresh, offline=args.offline)
    if args.games:
        games = games[: args.games]
    if not games:
        sys.exit("No rated rapid games found.")
    if not TAGGER_OK:
        print(f"Warning: motif tagger unavailable ({TAGGER_ERROR}); moments will be untagged.")

    engine = Engine(find_stockfish(args.stockfish), args.threads)
    results = []
    t0 = time.time()
    try:
        for k, g in enumerate(games, 1):
            t = time.time()
            r = analyse_game(engine, g, args.user)
            results.append(r)
            c = Counter(m["type"] for m in r["moments"])
            print(f"[{k}/{len(games)}] vs {r['opponent']:<20} {r['result']}  missed {c['spot_missed']}, "
                  f"found {c['spot_found']}, allowed {c['guard_allowed']}  ({time.time() - t:.0f}s)", flush=True)
    except KeyboardInterrupt:
        print("\nStopped early; writing a report on the games done so far.")
    finally:
        engine.close()

    settings = {"games": len(results), "mistake_drop": MISTAKE_DROP, "found_max_drop": FOUND_MAX_DROP,
                "min_gain": MIN_GAIN, "max_solver_moves": MAX_SOLVER_MOVES, "max_quiet_moves": MAX_QUIET_MOVES,
                "found_min_cp": FOUND_MIN_CP, "fast_depth": FAST_DEPTH,
                "deep_depth": DEEP_DEPTH}
    build_report(results, args.user, settings)
    print(f"\nDone in {(time.time() - t0) / 60:.1f} min. Report: {OUT / 'report.html'}")


if __name__ == "__main__":
    main()
