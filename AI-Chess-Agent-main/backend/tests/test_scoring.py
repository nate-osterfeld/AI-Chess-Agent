import chess
import chess.engine
import pytest

import scoring
from scoring import (clamp_cp, white_cp, describe_score, classify_loss, validate_puzzle, Verdict)
from conftest import needs_stockfish, STOCKFISH

W = chess.WHITE
FEN_BEFORE_MATE = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"


def pov(cp=None, mate=None):
    return chess.engine.PovScore(chess.engine.Mate(mate) if mate is not None else chess.engine.Cp(cp), W)


class FakeEngine:
    """Returns scripted multi-PV results so each validator branch can be tested exactly."""
    def __init__(self, fen, best_uci, best_cp, second_cp):
        self.board = chess.Board(fen)
        self.infos = [
            {"pv": [chess.Move.from_uci(best_uci)], "score": pov(best_cp if self.board.turn == W else -best_cp)},
            {"pv": [list(self.board.legal_moves)[0]], "score": pov(second_cp if self.board.turn == W else -second_cp)},
        ]

    def analyse(self, board, limit, multipv=1):
        return self.infos[:multipv]


def cand(fen=FEN_BEFORE_MATE, move="d3", loss=500, after=0):
    return {"puzzle_fen": fen, "move": move, "loss_cp": loss, "mover_after_cp": after}


# ---------------- score helpers ----------------
def test_mate_scores_are_capped():
    assert white_cp(pov(mate=3)) == scoring.CP_CAP
    assert white_cp(pov(mate=-1)) == -scoring.CP_CAP
    assert clamp_cp(99999) == scoring.CP_CAP


def test_describe_score_uses_one_unit_system():
    assert describe_score(pov(cp=35)) == "+0.35 pawns (White's view)"
    assert describe_score(pov(mate=-2)) == "Mate in 2 for Black"
    assert "pawns" not in describe_score(pov(mate=4))


@pytest.mark.parametrize("loss,label", [(0, None), (49, None), (50, "inaccuracy"), (99, "inaccuracy"),
                                        (100, "mistake"), (199, "mistake"), (200, "blunder"), (2000, "blunder")])
def test_severity_thresholds(loss, label):
    assert classify_loss(loss) == label


# ---------------- validator branches (scripted engine) ----------------
def test_accepts_clear_best_move_and_sets_it_from_the_analysis():
    c = cand()
    v = validate_puzzle(FakeEngine(FEN_BEFORE_MATE, "h5f7", 1000, 100), c)
    assert v.ok and c["best_move"] == "Qxf7#" and c["margin_cp"] == 900


def test_rejects_ambiguous_best_move():
    assert validate_puzzle(FakeEngine(FEN_BEFORE_MATE, "h5f7", 120, 100), cand()).code == "AMBIGUOUS_BEST_MOVE"


def test_rejects_when_engine_agrees_with_played_move():
    assert validate_puzzle(FakeEngine(FEN_BEFORE_MATE, "h5f7", 900, 0), cand(move="Qxf7#")).code == "PLAYED_IS_BEST"


def test_rejects_small_loss():
    assert validate_puzzle(FakeEngine(FEN_BEFORE_MATE, "h5f7", 900, 0), cand(loss=60)).code == "LOSS_TOO_SMALL"


def test_rejects_already_lost_positions():
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 4 4"
    assert validate_puzzle(FakeEngine(fen, "g8e7", -900, -1000), cand(fen=fen, move="Nxe4")).code == "ALREADY_LOST"


def test_rejects_when_still_winning_after_the_mistake():
    assert validate_puzzle(FakeEngine(FEN_BEFORE_MATE, "h5f7", 1000, 100), cand(after=900)).code == "STILL_WINNING"


def test_rejects_forced_move_positions():
    fen = "7k/8/8/8/8/8/6q1/7K w - - 0 1"     # White is in check; Kxg2 is the only legal move
    legal = list(chess.Board(fen).legal_moves)
    assert len(legal) == 1
    v = validate_puzzle(FakeEngine(fen, legal[0].uci(), 0, 0), cand(fen=fen, move="Kxg2"))
    assert v.code == "FORCED_MOVE"


def test_rejects_garbage_fen_and_illegal_played_move():
    assert validate_puzzle(None, cand(fen="not a fen")).code == "BAD_FEN"
    assert validate_puzzle(None, cand(move="Ke5")).code == "ILLEGAL_PLAYED_MOVE"
    assert validate_puzzle(None, cand(fen="8/8/8/8/8/8/8/8 w - - 0 1")).code == "ILLEGAL_POSITION"


# ---------------- validator with the real engine ----------------
@needs_stockfish
def test_real_engine_accepts_mate_in_one_puzzle():
    with chess.engine.SimpleEngine.popen_uci(STOCKFISH) as engine:
        c = cand(move="d3", loss=1000, after=0)
        v = validate_puzzle(engine, c)
    assert v.ok, v
    assert c["best_move"] == "Qxf7#"


@needs_stockfish
def test_real_engine_rejects_starting_position_as_ambiguous():
    start = chess.STARTING_FEN
    with chess.engine.SimpleEngine.popen_uci(STOCKFISH) as engine:
        v = validate_puzzle(engine, cand(fen=start, move="a3", loss=300, after=0))
    assert v.code == "AMBIGUOUS_BEST_MOVE"
