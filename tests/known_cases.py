"""Known positions: the diagnostic must classify these correctly.

Usage: python tests/known_cases.py /path/to/stockfish
"""
import sys
sys.path.insert(0, "pipeline")
import diagnose as D

def g(pgn, url):
    return {"url": url, "pgn": pgn, "end_time": 1, "white": {"username": "TestPlayer", "rating": 1100, "result": "win"},
            "black": {"username": "opp", "rating": 1100, "result": "resigned"}}

CASES = {
    "free queen taken":  ("1. e4 e5 2. Nf3 Qh4 3. Nxh4 Nc6 4. Nf3", ("spot_found", "Free piece")),
    "free queen missed": ("1. e4 e5 2. Nf3 Qh4 3. d3 Qxe4+ 4. Be2", ("spot_missed", "Free piece")),
    "smothered found":   ("1. e4 c6 2. Nc3 d5 3. Nf3 dxe4 4. Nxe4 Nd7 5. Qe2 Ngf6 6. Nd6#", ("spot_found", "Smothered mate")),
    "smothered missed":  ("1. e4 c6 2. Nc3 d5 3. Nf3 dxe4 4. Nxe4 Nd7 5. Qe2 Ngf6 6. d3 Nxe4 7. dxe4", ("spot_missed", "Smothered mate")),
    "recapture is not a tactic": ("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc6 dxc6 5. O-O", None),
    "hung knight":       ("1. e4 e5 2. Nf3 Nc6 3. Ng5 Qxg5 4. d4", ("guard_allowed", "Free piece")),
}
eng = D.Engine(sys.argv[1], 2)
ok = True
for name, (pgn, want) in CASES.items():
    r = D.analyse_game(eng, g(pgn, name), "TestPlayer")
    got = [(m["type"], m["motif"], m["move_label"], " ".join(m["line_san"])) for m in r["moments"]]
    hit = want is None and not got or want is not None and any(x[:2] == want for x in got)
    ok &= bool(hit)
    print("PASS" if hit else "FAIL", name, "->", got)
eng.close()
sys.exit(0 if ok else 1)
