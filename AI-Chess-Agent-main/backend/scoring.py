"""
Scoring helpers and the deterministic puzzle validator ("Gate 1").

* Mate scores are capped, so the UI never shows values like -100.35 pawns.
* Mistakes get a severity label from fixed centipawn-loss thresholds.
* validate_puzzle() is the Stockfish check from the original proposal: a
  candidate only becomes a puzzle if the position is legal, the best move is
  clearly better than every alternative, and the game wasn't already decided.
  It is plain code. No LLM is involved.
"""
import os
import shutil
from dataclasses import dataclass
from typing import Optional

import chess
import chess.engine

# ---- tunable constants (state these in the report) -------------------------
MATE_SCORE = 10_000        # python-chess mate_score used when converting to centipawns
CP_CAP = 1_000             # scores are clamped to +/-10 pawns
INACCURACY_CP = 50         # loss thresholds, in centipawns
MISTAKE_CP = 100
BLUNDER_CP = 200
MIN_PUZZLE_LOSS_CP = MISTAKE_CP   # candidates below this are never puzzles
MIN_UNIQUE_MARGIN_CP = 50  # best move must beat the 2nd-best move by at least this
DECIDED_CP = 800           # +/-8 pawns: the game is already decided
MAX_PUZZLES_PER_SIDE = 3
MAX_CANDIDATES_PER_SIDE = 8   # hard cap on how many candidates the validator will examine
ANALYSIS_DEPTH = 12


# ---- engine location --------------------------------------------------------
def find_stockfish() -> Optional[str]:
    """STOCKFISH_PATH env var, then PATH, then a binary next to this file."""
    candidates = [os.getenv("STOCKFISH_PATH")]
    candidates.append(shutil.which("stockfish"))
    here = os.path.dirname(os.path.abspath(__file__))
    for name in ("stockfish.exe", "stockfish"):
        candidates.append(os.path.join(here, name))
        candidates.append(os.path.join(".", name))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


# ---- score helpers ----------------------------------------------------------
def clamp_cp(cp: int) -> int:
    return max(-CP_CAP, min(CP_CAP, cp))


def white_cp(score: chess.engine.PovScore) -> int:
    """Centipawns from White's point of view, with mates converted and capped."""
    return clamp_cp(score.white().score(mate_score=MATE_SCORE))


def mover_cp(score: chess.engine.PovScore, color: bool) -> int:
    cp = white_cp(score)
    return cp if color == chess.WHITE else -cp


def describe_score(score: chess.engine.PovScore) -> str:
    """Human-readable score in ONE unit system: '+0.35' pawns, or 'Mate in 3 for White'."""
    white = score.white()
    if white.is_mate():
        n = white.mate()
        side = "White" if n > 0 else "Black"
        return f"Mate in {abs(n)} for {side}" if n != 0 else "Checkmate"
    return f"{white.score() / 100.0:+.2f} pawns (White's view)"


def classify_loss(loss_cp: int) -> Optional[str]:
    if loss_cp >= BLUNDER_CP:
        return "blunder"
    if loss_cp >= MISTAKE_CP:
        return "mistake"
    if loss_cp >= INACCURACY_CP:
        return "inaccuracy"
    return None


# ---- puzzle validator -------------------------------------------------------
@dataclass
class Verdict:
    ok: bool
    code: str      # "OK" or a stable failure code
    detail: str = ""


def validate_puzzle(engine: chess.engine.SimpleEngine, cand: dict, depth: int = ANALYSIS_DEPTH) -> Verdict:
    """Deterministic checks on one candidate. On success, sets cand['best_move']
    (SAN) and cand['margin_cp'] from the multi-PV analysis, so the best move
    always comes from the same analysis that justified the puzzle."""
    try:
        board = chess.Board(cand["puzzle_fen"])
    except ValueError:
        return Verdict(False, "BAD_FEN", "puzzle position is not a valid FEN")
    if not board.is_valid():
        return Verdict(False, "ILLEGAL_POSITION", "puzzle position is not a legal chess position")
    if board.is_game_over():
        return Verdict(False, "GAME_OVER", "no moves are possible in this position")

    try:
        played = board.parse_san(cand["move"])
    except ValueError:
        return Verdict(False, "ILLEGAL_PLAYED_MOVE", f"{cand['move']} is not legal here")

    if cand["loss_cp"] < MIN_PUZZLE_LOSS_CP:
        return Verdict(False, "LOSS_TOO_SMALL", f"loss {cand['loss_cp']} cp is below {MIN_PUZZLE_LOSS_CP}")

    if board.legal_moves.count() < 2:
        return Verdict(False, "FORCED_MOVE", "only one legal move, so there is nothing to solve")

    infos = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=2)
    best_move = infos[0]["pv"][0]
    if best_move == played:
        return Verdict(False, "PLAYED_IS_BEST", "engine now agrees with the move that was played")

    best_cp = mover_cp(infos[0]["score"], board.turn)
    second_cp = mover_cp(infos[1]["score"], board.turn) if len(infos) > 1 else -CP_CAP
    margin = best_cp - second_cp
    if margin < MIN_UNIQUE_MARGIN_CP:
        return Verdict(False, "AMBIGUOUS_BEST_MOVE",
                       f"best move beats the runner-up by only {margin} cp, so the puzzle has no single answer")

    if best_cp <= -DECIDED_CP:
        return Verdict(False, "ALREADY_LOST", "the side to move was already lost before this move")
    after_cp = cand["mover_after_cp"]
    if after_cp >= DECIDED_CP:
        return Verdict(False, "STILL_WINNING", "the side to move is still winning big after this move")

    cand["best_move"] = board.san(best_move)
    cand["margin_cp"] = margin
    return Verdict(True, "OK")
