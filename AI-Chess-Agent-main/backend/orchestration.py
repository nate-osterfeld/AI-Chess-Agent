"""
Code-level enforcement of the orchestrator's required specialist calls.

The Head Coach prompt says "you MUST call both specialists", but a prompt is
only a request. This module checks the tool-call trace after the run and, if a
specialist was skipped, re-runs the orchestrator with an explicit correction
(up to a hard cap). The outcome is reported honestly in the API response.
"""
from typing import Awaitable, Callable, List

MAX_ENFORCEMENT_ATTEMPTS = 3

# Prefix each specialist's tools write into the trace, e.g. "Game Analyst -> inspect_board_..."
GAME_ANALYST = "Game Analyst"
PUZZLE_DESIGNER = "Puzzle Designer"


def specialists_called(trace: List[str]) -> set:
    return {entry.split(" -> ")[0] for entry in trace if " -> " in entry}


def missing_specialists(trace: List[str], need_designer: bool = True) -> List[str]:
    called = specialists_called(trace)
    required = [GAME_ANALYST] + ([PUZZLE_DESIGNER] if need_designer else [])
    return [name for name in required if name not in called]


async def run_with_required_specialists(
    run_fn: Callable[[str], Awaitable],
    prompt: str,
    trace: List[str],
    need_designer: bool = True,
    max_attempts: int = MAX_ENFORCEMENT_ATTEMPTS,
):
    """Run the orchestrator until both specialists have used their tools, or give up.

    `trace` is the shared tool-call log that the tools append to; it is read
    here and never cleared, so the final trace shows every attempt.
    Returns (result, status) where status = {attempts, verified, missing}.
    """
    current = prompt
    attempt = 0
    while True:
        attempt += 1
        result = await run_fn(current)
        missing = missing_specialists(trace, need_designer)
        if not missing:
            return result, {"attempts": attempt, "verified": True, "missing": []}
        trace.append(f"Enforcement -> attempt {attempt}: specialist tools not used by {', '.join(missing)}")
        if attempt >= max_attempts:
            return result, {"attempts": attempt, "verified": False, "missing": missing}
        names = " and ".join(f"`consult_{n.lower().replace(' ', '_')}`" for n in missing)
        current = (
            prompt
            + f"\n\nCORRECTION: your previous attempt did not use {names} properly. "
              f"Call {names} now, using their results, before you return the final answer."
        )
