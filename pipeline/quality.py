"""Puzzle quality gate: every move the solver has to find must be the only good move.

This is the rule Lichess uses to generate its puzzles (lichess-puzzler, finder.is_valid_attack):
the best move's winning chances must beat the second-best move's by more than 0.7. A mate in one
also counts when no non-mating move keeps winning chances above 0.6, and any mate is accepted.

  * A line is cut at the first later solver move that isn't the only good move, so a puzzle never
    asks you to find a quiet "any reasonable move" (like castling in the middle of a combination).
  * The first move must be the engine's best, and better than the second-best by `first_gap`.
    Lichess uses 0.7; positions from club games are often already lopsided, so several moves win.
    On one ~1100 player's 266 puzzles: 0.7 kept 59, 0.5 kept 88, 0.3 kept 136, 0.2 kept 171.
    The default is 0.3 (config "only_move_gap"). A dropped puzzle still counts in your game stats.
"""
from __future__ import annotations

import math

import chess

ONLY_MOVE_GAP = 0.7       # lichess-puzzler: win_chances(best) > win_chances(second) + 0.7
FIRST_MOVE_GAP = 0.3      # first move: see the docstring
MATE1_NONMATE_MAX = 0.6   # lichess-puzzler: a non-mating second move must stay below this
PAIR_DEPTH = 18


def win_chances(m: dict) -> float:
    if m.get("mate") is not None:
        return 1.0 if m["mate"] > 0 else -1.0
    cp = m.get("cp") or 0
    return 2 / (1 + math.exp(-0.00368208 * cp)) - 1


def only_move(pair: list, move: str, gap_needed: float = ONLY_MOVE_GAP) -> tuple[bool, str]:
    """Is `move` the only good move given the engine's top two? Returns (ok, reason)."""
    if not pair:
        return False, "no engine answer"
    best = pair[0]
    if best["uci"] != move:
        if best.get("mate") == 1 and len(pair) > 1 and pair[1].get("mate") == 1 and pair[1]["uci"] == move:
            return True, "one of several mates in one"
        return False, f"engine prefers {best['uci']}"
    if len(pair) < 2:
        return True, "only legal move"
    second = pair[1]
    if best.get("mate") == 1:
        if second.get("mate") == 1 or win_chances(second) <= MATE1_NONMATE_MAX:
            return True, "mate in one"
        return False, "mate in one, but other moves also win easily"
    gap = win_chances(best) - win_chances(second)
    if gap > gap_needed:
        return True, f"only move (gap {gap:.2f})"
    return False, f"{second['uci']} is nearly as good (gap {gap:.2f})"


def gate(engine, fen: str, solution: list, depth: int = PAIR_DEPTH, first_gap: float = FIRST_MOVE_GAP) -> dict:
    """Check a puzzle line. Returns {'keep', 'solution', 'reason', 'cut_at'}.

    The kept line always ends on a solver move. `cut_at` is the index of the first solver move
    that failed (None if the whole line passed)."""
    board = chess.Board(fen)
    kept, cut_at, reason = [], None, "ok"
    for i, uci in enumerate(solution):
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            cut_at, reason = i, f"illegal move {uci}"
            break
        if i % 2 == 0:  # solver's turn
            ok, why = only_move(engine.pair(board, depth), uci, first_gap if i == 0 else ONLY_MOVE_GAP)
            if not ok:
                cut_at, reason = i, why
                break
        kept.append(uci)
        board.push(move)
    while kept and len(kept) % 2 == 0:  # end on the solver's move
        kept.pop()
    return {"keep": bool(kept), "solution": kept, "reason": reason, "cut_at": cut_at}
