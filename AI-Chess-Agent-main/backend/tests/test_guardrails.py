import pytest

from guardrails import (GuardrailError, validate_pgn, validate_question, find_leaks,
                        guard_hint, is_answer_request)

SCHOLARS_MATE = "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7#"
FEN_BEFORE_MATE = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"


# ---------------- input guardrail: PGN ----------------
def test_valid_pgn_passes():
    assert len(list(validate_pgn(SCHOLARS_MATE).mainline_moves())) == 7


@pytest.mark.parametrize("bad", ["", "   \n  ", None])
def test_empty_pgn_blocked(bad):
    with pytest.raises(GuardrailError) as e:
        validate_pgn(bad)
    assert e.value.code == "EMPTY_PGN"


def test_non_chess_text_blocked():
    with pytest.raises(GuardrailError) as e:
        validate_pgn("hello, what is the weather like today?")
    assert e.value.code in {"NO_MOVES", "ILLEGAL_MOVE", "NO_GAME"}


def test_illegal_move_blocked_with_location():
    # "2. Ke5" is illegal; before the fix this was silently truncated to 2 plies.
    with pytest.raises(GuardrailError) as e:
        validate_pgn("1. e4 e5 2. Ke5")
    assert e.value.code == "ILLEGAL_MOVE"
    assert "move 2" in e.value.message and "White" in e.value.message


def test_illegal_move_later_in_game_blocked():
    with pytest.raises(GuardrailError) as e:
        validate_pgn("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc6 dxc6 5. Qh8")
    assert e.value.code == "ILLEGAL_MOVE"


def test_headers_only_pgn_blocked():
    with pytest.raises(GuardrailError) as e:
        validate_pgn('[Event "Casual"]\n[White "A"]\n[Black "B"]\n\n*')
    assert e.value.code == "NO_MOVES"


def test_too_long_game_blocked():
    with pytest.raises(GuardrailError) as e:
        validate_pgn("1. Nf3 Nf6 2. Ng1 Ng8 3. Nf3 Nf6 4. Ng1 Ng8", max_plies=4)
    assert e.value.code == "GAME_TOO_LONG"


def test_oversized_input_blocked():
    with pytest.raises(GuardrailError) as e:
        validate_pgn("1. e4 " * 20000)
    assert e.value.code == "PGN_TOO_LONG"


def test_question_validation():
    assert validate_question("  why?  ") == "why?"
    for bad in ("", "   ", None, "x" * 5000):
        with pytest.raises(GuardrailError):
            validate_question(bad)


# ---------------- output guardrail: hint leaks ----------------
@pytest.mark.parametrize("leaky", [
    "Play Qxf7# and it's over.",
    "The best move is Qxf7+.",
    "Try h5f7 here.",
    "Move the queen from h5 to f7.",
    "Queen to f7 wins.",
    "The queen takes on f7!",
    "Qf7 is mate.",
])
def test_leaky_hints_caught(leaky):
    assert find_leaks(leaky, FEN_BEFORE_MATE, "h5f7"), leaky


@pytest.mark.parametrize("clean", [
    "Look at the weakest square near Black's king.",
    "Black's f7 pawn is only protected by the king.",
    "Which of your pieces can attack that pawn with check?",
    "The queen on h5 is already active; what does the bishop on c4 aim at?",
])
def test_clean_hints_pass(clean):
    assert find_leaks(clean, FEN_BEFORE_MATE, "h5f7") == []


def test_best_move_accepted_as_san():
    assert find_leaks("Play Qxf7#", FEN_BEFORE_MATE, "Qxf7#")


def test_redaction_removes_the_move():
    safe, leaks = guard_hint("Play Qxf7# now.", FEN_BEFORE_MATE, "h5f7")
    assert leaks and "Qxf7" not in safe and "[move hidden]" in safe


def test_redaction_of_overlapping_matches_leaves_no_leak():
    safe, _ = guard_hint("Queen to f7, that is Qxf7#, h5f7!", FEN_BEFORE_MATE, "h5f7")
    assert find_leaks(safe, FEN_BEFORE_MATE, "h5f7") == []


def test_pawn_push_square_name_is_not_a_leak_but_play_e4_is():
    fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    assert find_leaks("Control the e4 square.", fen, "e2e4") == []
    assert find_leaks("Play e4 to take the center.", fen, "e2e4")


@pytest.mark.parametrize("q,expected", [
    ("What's the answer?", True), ("just show me the solution", True),
    ("I give up", True), ("what should I have played?", True),
    ("Hint please", False), ("Why was my move a blunder?", False),
])
def test_answer_request_detection(q, expected):
    assert is_answer_request(q) is expected
