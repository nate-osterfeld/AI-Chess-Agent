"""
Evaluator-optimizer loop for puzzle hints, with a hard iteration cap.

    generate hint  ->  deterministic evaluator (does it leak the best move?)
        ^                       |
        |   leak found + attempts left
        +-- revise via LLM agent +

The evaluator is plain code (guardrails.find_leaks), so a hint can never pass
by "sounding fine". If the cap is reached and the hint still leaks, the leaking
text is redacted. A leaking hint is never shown to the player.
"""
from dataclasses import dataclass, field
from typing import Awaitable, Callable, List, Optional

from guardrails import find_leaks, guard_hint

MAX_HINT_ATTEMPTS = 3   # total generations: the original plus up to 2 revisions

# revise(current_hint, leaked_texts) -> new_hint
ReviseFn = Callable[[str, List[str]], Awaitable[str]]


@dataclass
class HintOutcome:
    problem_markdown: str
    attempts: int
    redacted: bool = False
    notes: List[str] = field(default_factory=list)   # one line per leak found


async def enforce_hint_policy(
    problem_markdown: str,
    fen: str,
    best_move: str,
    revise: Optional[ReviseFn] = None,
    max_attempts: int = MAX_HINT_ATTEMPTS,
) -> HintOutcome:
    text = problem_markdown or ""
    attempts = 1
    notes: List[str] = []

    leaks = find_leaks(text, fen, best_move)
    while leaks:
        notes.append(f"attempt {attempts}: hint leaked {[l.text for l in leaks]}")
        if revise is None or attempts >= max_attempts:
            break
        try:
            text = await revise(text, [l.text for l in leaks])
        except Exception as exc:   # an LLM failure must not break the whole analysis
            notes.append(f"attempt {attempts + 1}: reviser failed ({type(exc).__name__})")
            break
        attempts += 1
        leaks = find_leaks(text, fen, best_move)

    redacted = False
    if leaks:
        text, _ = guard_hint(text, fen, best_move, redact=True)
        redacted = True
    return HintOutcome(problem_markdown=text, attempts=attempts, redacted=redacted, notes=notes)
