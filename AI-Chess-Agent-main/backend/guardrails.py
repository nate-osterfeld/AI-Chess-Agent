"""
Deterministic guardrails for ChessHeads (plain code, no LLM).

INPUT guardrail
    validate_pgn()  - rejects empty input, garbage text, and illegal moves
                      BEFORE any agent or Stockfish call runs.

OUTPUT guardrail
    find_leaks() / guard_hint() - checks that a puzzle hint does not reveal the
                      best move (SAN, UCI, or plain-English form).

Why validate_pgn checks game.errors: python-chess does NOT raise on an illegal
move. It stores the problem in `game.errors` and silently stops reading moves,
which is how "1. e4 e5 2. Ke5" used to be truncated to 2 plies and analyzed as
if nothing was wrong.
"""
import io
import re
from dataclasses import dataclass

import chess
import chess.pgn

MAX_PGN_CHARS = 50_000   # sanity cap so huge pastes never reach Stockfish or the agents
MAX_PLIES = 300          # ~150 full moves; keeps analysis time bounded
MAX_QUESTION_CHARS = 1_000


# ---------------------------------------------------------------------------
# INPUT GUARDRAIL: PGN validation
# ---------------------------------------------------------------------------
class GuardrailError(ValueError):
    """An input failed validation. `code` is stable (used by tests and the UI)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def validate_pgn(pgn_text, max_plies: int = MAX_PLIES) -> chess.pgn.Game:
    """Return a parsed Game, or raise GuardrailError."""
    if pgn_text is None or not str(pgn_text).strip():
        raise GuardrailError("EMPTY_PGN", "Invalid PGN provided: the input is empty.")

    if len(pgn_text) > MAX_PGN_CHARS:
        raise GuardrailError(
            "PGN_TOO_LONG", f"That PGN is too long (limit {MAX_PGN_CHARS:,} characters)."
        )

    try:
        game = chess.pgn.read_game(io.StringIO(pgn_text))
    except Exception:  # malformed input must never crash the API
        raise GuardrailError("UNREADABLE_PGN", "That text could not be read as a PGN.")

    if game is None:
        raise GuardrailError("NO_GAME", "No chess game was found in that text.")

    valid_plies = len(list(game.mainline_moves()))

    if game.errors:
        bad_ply = valid_plies + 1
        move_no = (bad_ply + 1) // 2
        side = "White" if bad_ply % 2 == 1 else "Black"
        raise GuardrailError(
            "ILLEGAL_MOVE",
            f"Illegal or unreadable move at move {move_no} ({side}). "
            f"Only the first {valid_plies} half-moves are valid. Please check the PGN.",
        )

    if valid_plies == 0:
        raise GuardrailError(
            "NO_MOVES", "No chess moves were found. Please paste a PGN that includes moves."
        )

    if valid_plies > max_plies:
        raise GuardrailError(
            "GAME_TOO_LONG",
            f"That game has {valid_plies} half-moves; the limit is {max_plies}.",
        )

    return game


def validate_question(text) -> str:
    """Cheap deterministic check on chat input (the LLM topic guardrail runs after this)."""
    if text is None or not str(text).strip():
        raise GuardrailError("EMPTY_QUESTION", "Please type a question.")
    if len(text) > MAX_QUESTION_CHARS:
        raise GuardrailError(
            "QUESTION_TOO_LONG", f"Please keep questions under {MAX_QUESTION_CHARS} characters."
        )
    return text.strip()


# ---------------------------------------------------------------------------
# OUTPUT GUARDRAIL: a hint must not leak the best move
# ---------------------------------------------------------------------------
@dataclass
class Leak:
    kind: str    # "san", "uci", or "prose"
    text: str    # the exact text that matched
    span: tuple  # (start, end) in the checked string


_BOUND_L = r"(?<![A-Za-z0-9])"
_BOUND_R = r"(?![A-Za-z0-9\-])"

_ANSWER_REQUEST = re.compile(
    r"\b(answer|solution|solve it|reveal|show me the (?:move|answer|solution)|"
    r"tell me the (?:move|answer|solution)|what(?:'s| is| was) the (?:best )?move|"
    r"what should i have played|give up|i give up)\b",
    re.I,
)


def is_answer_request(question: str) -> bool:
    """True if the player is explicitly asking to be told the answer (not just a hint)."""
    return bool(question and _ANSWER_REQUEST.search(question))


def _to_move(board: chess.Board, best_move: str) -> chess.Move:
    """Accept the best move as UCI ('h5f7') or SAN ('Qxf7#')."""
    text = best_move.strip()
    try:
        move = chess.Move.from_uci(text)
        if move in board.legal_moves:
            return move
    except ValueError:
        pass
    return board.parse_san(text)  # raises ValueError subclasses if invalid


def _patterns(board: chess.Board, move: chess.Move):
    san = board.san(move)
    san_clean = san.rstrip("+#")
    frm, to = chess.square_name(move.from_square), chess.square_name(move.to_square)
    piece = board.piece_at(move.from_square)
    pats = []

    # --- SAN forms (case-sensitive: piece letters matter) ---
    variants = {san_clean, san_clean.replace("x", ""), san_clean.replace("=", "")}
    if san_clean.startswith("O-O"):
        variants.add(san_clean.replace("O", "0"))
    bare_pawn_push = re.fullmatch(r"[a-h][1-8]", san_clean) is not None
    for v in sorted(variants, key=len, reverse=True):
        if bare_pawn_push:
            # "e4" alone is just a square name, so only flag it right after a move verb
            pats.append(("san", re.compile(
                rf"\b(?:play|plays|push|pushes|move|moves|advance|try)\s+{re.escape(v)}\b", re.I)))
        else:
            pats.append(("san", re.compile(_BOUND_L + re.escape(v) + _BOUND_R)))

    # --- UCI / coordinate forms: h5f7, h5-f7, "h5 to f7" ---
    pats.append(("uci", re.compile(
        r"(?<![a-z0-9])" + rf"{frm}\s*(?:-|to|->|→)?\s*{to}[qrbn]?" + r"(?![a-z0-9])", re.I)))

    # --- plain English: "queen to f7", "the knight takes on e5" ---
    if piece is not None:
        name = chess.piece_name(piece.piece_type)
        pats.append(("prose", re.compile(
            rf"\b{name}\b[^.\n]{{0,25}}?\b(?:to|takes|captures|capturing)\b(?:\s+on)?\s+{to}\b", re.I)))
    return pats


def find_leaks(hint: str, fen: str, best_move: str) -> list:
    """Return a list of Leak objects (an empty list means the hint is clean)."""
    board = chess.Board(fen)
    move = _to_move(board, best_move)
    leaks = []
    for kind, pat in _patterns(board, move):
        for m in pat.finditer(hint):
            leaks.append(Leak(kind, m.group(0), m.span()))
    return leaks


def guard_hint(hint: str, fen: str, best_move: str, redact: bool = True):
    """Return (safe_hint, leaks). With redact=True, matched text is replaced."""
    leaks = find_leaks(hint, fen, best_move)
    if not leaks or not redact:
        return hint, leaks
    safe = hint
    last_start = len(hint) + 1
    for lk in sorted(leaks, key=lambda l: l.span[0], reverse=True):
        if lk.span[1] > last_start:   # overlaps a span we already replaced
            continue
        safe = safe[: lk.span[0]] + "[move hidden]" + safe[lk.span[1]:]
        last_start = lk.span[0]
    return safe, leaks
