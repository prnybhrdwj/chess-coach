"""Puzzle quality gate: positions with a known verdict.

Usage: python tests/puzzle_quality.py /path/to/stockfish

Each case came from a real game. Add a case for every confirmed "wrong puzzle" report.
"""
import sys

sys.path.insert(0, "pipeline")
import diagnose as D  # noqa: E402
import quality as Q  # noqa: E402

CASES = [
    # Reported 3 Dec 2026: Qxb7 Bc5 O-O O-O Bxh6. Bxh6 (engine's best), Qxb7 and Nc3 all win,
    # and the line padded with castling ended on a capture that looks like it hangs.
    ("several winning moves, padded line",
     "rn2kb1r/ppp2ppp/5q1n/4p3/2B1P3/1Q6/PPP2PPP/RNB1K2R w KQkq - 4 8",
     ["b3b7", "f8c5", "e1g1", "e8g8", "c1h6"], {"keep": False}),
    # From a real game: Qa4+ c6 Qxe4+ forks king and knight. Each White move is the only good one.
    ("forced queen fork",
     "r1bqkb1r/ppp2ppp/3p4/8/4n3/1Q6/PPP2PPP/RNB1KB1R w KQkq - 0 8",
     ["b3a4", "c7c6", "a4e4"], {"keep": True}),
    # From a real game: Qxf8+ Rxf8 Rxf8# (back-rank mate in 2).
    ("back-rank mate in 2",
     "5r1k/6pp/8/4b3/3q4/QP2N1P1/P4r1P/5RK1 w - - 0 32",
     ["a3f8", "f2f8", "f1f8"], {"keep": True}),
]

eng = D.Engine(sys.argv[1], 2)
ok = True
for name, fen, line, want in CASES:
    got = Q.gate(eng, fen, line)
    hit = got["keep"] == want["keep"]
    ok &= hit
    print("PASS" if hit else "FAIL", name, "->", got)
eng.close()
sys.exit(0 if ok else 1)
