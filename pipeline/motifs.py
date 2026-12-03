"""Motif detectors on top of Lichess's tagger.

* quiet_motif: names what a non-check, non-capture key move actually does
  (fork, double attack, mate threat, attack on a pinned piece, skewer, pin,
  trapped piece, discovered attack, promotion threat). Only if none applies is
  it a true "Quiet move": no immediate threat, but it sets up one that can't be met.
* endgame_idea: trading into a won king-and-pawn ending, or running a passed pawn.
* stalemate_in: does a line end in stalemate?
"""
from __future__ import annotations

from typing import List, Optional

import chess
from chess import BISHOP, KING, KNIGHT, PAWN, QUEEN, ROOK

VAL = {PAWN: 1, KNIGHT: 3, BISHOP: 3, ROOK: 5, QUEEN: 9, KING: 100}
PIECES = (KNIGHT, BISHOP, ROOK, QUEEN)


def _val(p: chess.Piece) -> int:
    return VAL[p.piece_type]


def _threatened(b: chess.Board, sq: int, by_value: int) -> bool:
    """Is the piece on sq worth attacking with a piece of value by_value? (undefended, or worth more)"""
    p = b.piece_at(sq)
    if p is None or p.piece_type == KING:
        return False
    return _val(p) > by_value or not b.attackers(p.color, sq)


def _beyond(b: chess.Board, frm: int, to: int) -> Optional[int]:
    """First occupied square past `to` on the straight line from `frm` through `to`."""
    df = chess.square_file(to) - chess.square_file(frm)
    dr = chess.square_rank(to) - chess.square_rank(frm)
    if df and dr and abs(df) != abs(dr):
        return None
    sf, sr = (df > 0) - (df < 0), (dr > 0) - (dr < 0)
    f, r = chess.square_file(to) + sf, chess.square_rank(to) + sr
    while 0 <= f < 8 and 0 <= r < 8:
        s = chess.square(f, r)
        if b.piece_at(s):
            return s
        f, r = f + sf, r + sr
    return None


def _pinned(b: chess.Board, sq: int) -> bool:
    """Piece on sq is pinned, to its king or to a more valuable piece behind it."""
    p = b.piece_at(sq)
    if p is None or p.piece_type == KING:
        return False
    if b.is_pinned(p.color, sq):
        return True
    for a in b.attackers(not p.color, sq):
        if b.piece_at(a).piece_type in (BISHOP, ROOK, QUEEN):
            x = _beyond(b, a, sq)
            if x is not None:
                xp = b.piece_at(x)
                if xp.color == p.color and _val(xp) > _val(p):
                    return True
    return False


def _trapped(b: chess.Board, sq: int) -> bool:
    """Piece on sq (its side to move) is under real attack and has no safe square."""
    p = b.piece_at(sq)
    if p is None or p.piece_type in (PAWN, KING) or b.turn != p.color:
        return False
    attackers = [_val(b.piece_at(a)) for a in b.attackers(not p.color, sq)]
    if not attackers or not _threatened(b, sq, min(attackers)):
        return False
    for m in b.legal_moves:
        if m.from_square != sq:
            continue
        cap = b.piece_at(m.to_square)
        if cap and _val(cap) >= _val(p):
            return False
        bb = b.copy(stack=False)
        bb.push(m)
        att = [_val(bb.piece_at(a)) for a in bb.attackers(not p.color, m.to_square)]
        if not att or (min(att) >= _val(p) and bb.attackers(p.color, m.to_square)):
            return False
    return True


def _mate_threat(b: chess.Board) -> bool:
    """Side that just moved would mate in one if it could move again."""
    if b.is_check():
        return False
    nb = b.copy(stack=False)
    nb.push(chess.Move.null())
    for m in list(nb.legal_moves):
        nb.push(m)
        mate = nb.is_checkmate()
        nb.pop()
        if mate:
            return True
    return False


def quiet_motif(board: chess.Board, line: List[chess.Move], threat=None) -> str:
    """board: position before the key move (solver to move). line[0] is the quiet key move.

    threat(b_after) -> (mate_in or None, best_move or None): what the solver would do if it could
    move again (null-move search). Lets us see mate threats longer than one move, and what a
    truly quiet move is preparing."""
    solver = board.turn
    mv = line[0]
    b = board.copy(stack=False)
    b.push(mv)
    mover = b.piece_at(mv.to_square)
    mval = _val(mover)
    opp = [s for s in chess.SQUARES if b.piece_at(s) and b.piece_at(s).color != solver]

    own = [s for s in b.attacks(mv.to_square) if s in opp]
    targets = [s for s in own if _threatened(b, s, mval)]
    # a defended piece still counts if its only defenders are pieces the same move attacks (e.g. Q guarding B)
    targets += [s for s in own if s not in targets and b.piece_at(s).piece_type != KING
                and set(b.attackers(b.piece_at(s).color, s)) <= set(targets)
                and _val(b.piece_at(s)) >= mval]
    pinned = [s for s in own if _pinned(b, s) and b.piece_at(s).piece_type != PAWN]
    disc = []
    for s in opp:
        if s in own:
            continue
        new = [a for a in b.attackers(solver, s) if a != mv.to_square and a not in board.attackers(solver, s)]
        if new and _threatened(b, s, min(_val(b.piece_at(a)) for a in new)):
            disc.append(s)
    skewer = pin = False
    if mover.piece_type in (BISHOP, ROOK, QUEEN):
        for s in own:
            x = _beyond(b, mv.to_square, s)
            if x is None or b.piece_at(x).color == solver:
                continue
            front, back = b.piece_at(s), b.piece_at(x)
            if _val(back) > _val(front):
                pin = pin or front.piece_type != PAWN
            elif _threatened(b, s, mval) and (not b.attackers(back.color, x) or _val(back) > mval):
                skewer = True
    mate = _mate_threat(b)
    tmove = None
    if threat is not None:
        tm, tmove = threat(b)
        mate = mate or (tm is not None and 0 < tm <= 3)
    # clearance: the key move vacates a square that the follow-up (threat or next solver move) uses
    follow = [x for x in [tmove, line[2] if len(line) > 2 else None] if x is not None]
    clearance = any(x.to_square == mv.from_square or mv.from_square in chess.SquareSet.between(x.from_square, x.to_square)
                    for x in follow if x.from_square != mv.to_square)
    # back-rank: the threatened mate lands on the opponent's back rank with a rook or queen
    back_rank = False
    if mate and tmove is not None:
        tb = b.copy(stack=False)
        tb.push(chess.Move.null())
        if tmove in tb.legal_moves:
            tb.push(tmove)
            k = tb.king(not solver)
            mp = tb.piece_at(tmove.to_square)
            home = 0 if solver == chess.BLACK else 7
            back_rank = (tb.is_checkmate() and k is not None and chess.square_rank(k) == home and mp is not None
                         and mp.piece_type in (ROOK, QUEEN) and chess.square_rank(tmove.to_square) == home)
    trapped = [s for s in own + disc if _trapped(b, s)]
    promo = mover.piece_type == PAWN and chess.square_rank(mv.to_square) == (6 if solver == chess.WHITE else 1)

    if back_rank:
        return "Back-rank weakness"
    if len(targets) >= 2:
        return "Fork (double attack)"   # one piece attacks two
    if disc:
        return "Discovered attack"      # moving one piece unleashes another's attack
    if clearance and (mate or targets):
        return "Clearance"              # the move vacates a square the follow-up needs
    if mate:
        return "Mate threat"
    if pinned:
        return "Pin (attack the pinned piece)"
    if skewer:
        return "Skewer"
    if pin:
        return "Pin"
    if trapped:
        return "Trapped piece"
    if promo:
        return "Promotion threat"
    if targets:                          # one direct threat: what happens to the attacked piece?
        return _single_target_outcome(board, line, targets[0])
    if tmove is not None:               # no direct threat: what is the quiet move preparing?
        tb = b.copy(stack=False)
        tb.push(chess.Move.null())
        if tmove in tb.legal_moves:
            tb.push(tmove)
            m2 = tb.piece_at(tmove.to_square)
            hits = [sq for sq in tb.attacks(tmove.to_square)
                    if tb.piece_at(sq) and tb.piece_at(sq).color != solver and _threatened(tb, sq, _val(m2))]
            if len(hits) + (1 if tb.is_check() else 0) >= 2:
                return "Fork (double attack)"
            if any(_trapped(tb, sq) for sq in chess.SQUARES
                   if tb.piece_at(sq) and tb.piece_at(sq).color != solver):
                return "Trapped piece"
    return "Quiet move"                 # no immediate threat; sets up one that can't be stopped


def _single_target_outcome(board: chess.Board, line: List[chess.Move], target: int) -> str:
    """Key move attacks one piece. Captured anyway -> trapped; it ran and dropped what it guarded
    -> deflection; something else fell -> double attack (the move made a second, hidden threat)."""
    b = board.copy(stack=False)
    b.push(line[0])
    where = target
    guarded = set(b.attacks(target))
    for k, m in enumerate(line[1:], 1):
        if m not in b.legal_moves:
            break
        if k % 2 == 1:                   # opponent's reply
            if m.from_square == where:
                where = m.to_square
        elif b.is_capture(m):            # solver's capture
            if m.to_square == where:
                return "Trapped piece"
            moved = where != target and m.to_square in guarded and m.to_square not in b.attacks(where)
            return "Deflection" if moved else "Unclassified"
        b.push(m)
    return "Unclassified"


# ---------------------------------------------------------------------------
def _has_pieces(b: chess.Board) -> bool:
    return any(b.pieces(pt, c) for pt in PIECES for c in (chess.WHITE, chess.BLACK))


def endgame_idea(board: chess.Board, pv: List[chess.Move], solver: chess.Color, result_cp: int,
                 min_cp: int = 300) -> Optional[dict]:
    """Trade into a won king-and-pawn ending (within 4 plies), or push a passed pawn to promotion (within 9)."""
    if result_cp < min_cp or not pv:
        return None
    if _has_pieces(board):
        b = board.copy(stack=False)
        for k, m in enumerate(pv[:4], 1):
            if m not in b.legal_moves:
                break
            b.push(m)
            if not _has_pieces(b):
                return {"kind": "pawn_ending", "line": pv[: min(len(pv), k + 2)]}
    b = board.copy(stack=False)
    for k, m in enumerate(pv[:9], 1):
        if m not in b.legal_moves:
            break
        if b.turn == solver and m.promotion:
            return {"kind": "promotion", "line": pv[:k]}
        b.push(m)
    return None


def stalemate_in(board: chess.Board, pv: List[chess.Move], max_plies: int = 6) -> Optional[int]:
    b = board.copy(stack=False)
    for k, m in enumerate(pv[:max_plies], 1):
        if m not in b.legal_moves:
            return None
        b.push(m)
        if b.is_stalemate():
            return k
    return None


# ---------------------------------------------------------------------------
# Line-level detectors (from the tactics list the taxonomy follows): discovered check, overloading, battery
def line_tags(board: chess.Board, line: List[chess.Move]) -> List[str]:
    """Extra tags for a solver line starting from `board` (solver to move)."""
    solver = board.turn
    tags: List[str] = []
    b = board.copy(stack=False)
    for k, m in enumerate(line):
        if m not in b.legal_moves:
            break
        nxt = line[k + 1] if k + 1 < len(line) else None
        if b.turn == solver:
            frm = m.from_square
            before = b.copy(stack=False)
            b.push(m)
            if b.is_check():
                checkers = set(b.checkers())
                if m.to_square not in checkers:
                    tags.append("discoveredCheck")
            # battery: the moving slider is backed by another slider on the same line it travelled
            p = b.piece_at(m.to_square)
            if p and p.piece_type in (BISHOP, ROOK, QUEEN) and (before.is_capture(m) or b.is_checkmate()):
                for a in b.attackers(solver, m.to_square):
                    ap = b.piece_at(a)
                    if a != m.to_square and ap.piece_type in (BISHOP, ROOK, QUEEN) and \
                            _collinear(a, frm, m.to_square) and _between(a, m.to_square, frm):
                        tags.append("battery")
                        break
        else:
            # overloading: opponent recaptures with a defender that was also guarding the next target
            if before_is_capture(b, m) and nxt is not None:
                d_from = m.from_square
                after = b.copy(stack=False)
                after.push(m)
                if nxt in after.legal_moves and after.is_capture(nxt):
                    target = nxt.to_square
                    # the defender left a second duty: the next capture is elsewhere, on a piece it was guarding
                    if target != m.to_square and target in b.attacks(d_from) and target not in after.attacks(m.to_square) \
                            and b.piece_at(target) is not None and b.piece_at(target).color == b.turn:
                        tags.append("overloading")
            b.push(m)
    return sorted(set(tags))


def before_is_capture(b: chess.Board, m: chess.Move) -> bool:
    return b.is_capture(m)


def _collinear(a: int, b_: int, c: int) -> bool:
    fa, ra, fb, rb, fc, rc = (chess.square_file(a), chess.square_rank(a), chess.square_file(b_),
                              chess.square_rank(b_), chess.square_file(c), chess.square_rank(c))
    return (fb - fa) * (rc - ra) == (rb - ra) * (fc - fa)


def _between(a: int, c: int, x: int) -> bool:
    """x lies on the segment from a to c (exclusive of a)."""
    return x in chess.SquareSet.between(a, c) or x == c


def perpetual(board: chess.Board, pv: List[chess.Move], plies: int = 6) -> bool:
    """Side to move gives check with every move of the first `plies` of the line (a perpetual)."""
    if len(pv) < plies:
        return False
    b = board.copy(stack=False)
    solver = b.turn
    for m in pv[:plies]:
        if m not in b.legal_moves:
            return False
        if b.turn == solver and not b.gives_check(m):
            return False
        b.push(m)
    return True
