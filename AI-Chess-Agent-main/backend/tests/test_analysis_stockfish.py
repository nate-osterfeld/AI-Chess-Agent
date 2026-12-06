"""Runs the real analysis pipeline against Stockfish (skipped if no engine is installed)."""
import pytest

import main
from guardrails import validate_pgn
from conftest import needs_stockfish, STOCKFISH

OPERA_GAME = ("1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 "
              "9. Bg5 b5 10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 "
              "15. Bxd7+ Nxd7 16. Qb8+ Nxb8 17. Rd8# 1-0")
SCHOLARS_MATE = "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7#"


@needs_stockfish
def test_full_game_analysis_is_capped_validated_and_complete():
    r = main.analyze_game_with_stockfish(validate_pgn(OPERA_GAME), STOCKFISH)
    assert r["total_plies"] == 33 and len(r["fens"]) == 34 and len(r["move_labels"]) == 34
    assert len(r["white_blunders"]) <= 3 and len(r["black_blunders"]) <= 3

    for b in r["white_blunders"] + r["black_blunders"]:
        assert b["best_move"] and b["best_move"] != b["move"]          # set by the validator
        assert b["severity"] in {"mistake", "blunder"}
        assert b["loss_cp"] >= 100 and b["margin_cp"] >= 50
        assert abs(b["eval_before"]) <= 10 and abs(b["eval_after"]) <= 10   # mate scores are capped
        assert b["eval_drop_pawns"] <= 0 and abs(b["eval_drop_pawns"]) <= 20
        assert "mover_after_cp" not in b                                    # internal field removed

    for d in r["validator_dropped"]:
        assert d["code"] and d["detail"]


@needs_stockfish
def test_short_game_ending_in_checkmate_does_not_crash():
    r = main.analyze_game_with_stockfish(validate_pgn(SCHOLARS_MATE), STOCKFISH)
    assert r["total_plies"] == 7
    # Black's 3...Nf6?? (allows mate in 1) must have been examined: kept or explicitly dropped.
    seen = [b["move"] for b in r["black_blunders"]] + [d["move"] for d in r["validator_dropped"]]
    assert "Nf6" in seen
