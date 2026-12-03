"""Make a fake Chess.com-style monthly archive of weak engine games for testing.

Usage: python tests/make_fixture.py /path/to/stockfish tests/fixture_games.json
"""
import chess, chess.engine, chess.pgn, json, sys, random
SF = sys.argv[1]; out = sys.argv[2]
random.seed(7)
eng = chess.engine.SimpleEngine.popen_uci(SF)
games = []
for gi in range(4):
    eng.configure({"Skill Level": 1, "Threads": 1})
    board = chess.Board(); g = chess.pgn.Game(); node = g
    while not board.is_game_over() and board.ply() < 120:
        mv = eng.play(board, chess.engine.Limit(time=0.02)).move
        board.push(mv); node = node.add_variation(mv)
        node.comment = "[%clk 0:0{}:{:02d}]".format(max(0, 9 - board.ply() // 14), random.randint(0, 59))
    me_white = gi % 2 == 0
    res = board.result(claim_draw=True)
    wr = {"1-0": "win", "0-1": "resigned", "1/2-1/2": "agreed", "*": "timeout"}[res]
    br = {"1-0": "resigned", "0-1": "win", "1/2-1/2": "agreed", "*": "win"}[res]
    w = {"username": "TestPlayer" if me_white else "Opp%d" % gi, "rating": 1100, "result": wr}
    b = {"username": "Opp%d" % gi if me_white else "TestPlayer", "rating": 1120, "result": br}
    g.headers.update({"Event": "Live Chess", "Site": "Chess.com", "White": w["username"], "Black": b["username"], "Result": res})
    games.append({"url": "https://www.chess.com/game/live/10000%d" % gi, "pgn": str(g), "time_class": "rapid",
                  "time_control": "600", "rules": "chess", "rated": True, "end_time": 1764000000 + gi * 3600,
                  "white": w, "black": b})
eng.quit()
json.dump({"games": games}, open(out, "w"), indent=1)
print(len(games), "games;", [g["pgn"].count(".") for g in games])
