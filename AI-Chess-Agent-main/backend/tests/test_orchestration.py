import asyncio

from orchestration import run_with_required_specialists, missing_specialists


def run(coro):
    return asyncio.run(coro)


def test_missing_specialists_detection():
    assert missing_specialists([]) == ["Game Analyst", "Puzzle Designer"]
    assert missing_specialists(["Game Analyst -> inspect_board_mechanics_tool"]) == ["Puzzle Designer"]
    assert missing_specialists(["Game Analyst -> x"], need_designer=False) == []


def test_verified_on_first_try():
    trace = []

    async def run_fn(prompt):
        trace.extend(["Game Analyst -> a", "Puzzle Designer -> b"])
        return "ok"

    result, status = run(run_with_required_specialists(run_fn, "p", trace))
    assert result == "ok" and status == {"attempts": 1, "verified": True, "missing": []}


def test_retries_with_correction_when_a_specialist_is_skipped():
    trace, prompts = [], []

    async def run_fn(prompt):
        prompts.append(prompt)
        trace.append("Game Analyst -> a")
        if len(prompts) >= 2:
            trace.append("Puzzle Designer -> b")
        return "done"

    _, status = run(run_with_required_specialists(run_fn, "base", trace))
    assert status["verified"] and status["attempts"] == 2
    assert "CORRECTION" in prompts[1] and "consult_puzzle_designer" in prompts[1]
    assert any(t.startswith("Enforcement ->") for t in trace)


def test_gives_up_at_the_cap_and_reports_honestly():
    trace, n = [], []

    async def run_fn(prompt):
        n.append(1)
        trace.append("Game Analyst -> a")
        return "partial"

    result, status = run(run_with_required_specialists(run_fn, "p", trace, max_attempts=3))
    assert len(n) == 3 and not status["verified"] and status["missing"] == ["Puzzle Designer"]


def test_designer_not_required_when_there_are_no_mistakes():
    trace = []

    async def run_fn(prompt):
        trace.append("Game Analyst -> a")
        return "x"

    _, status = run(run_with_required_specialists(run_fn, "p", trace, need_designer=False))
    assert status["verified"] and status["attempts"] == 1
