import asyncio

from evaluator import enforce_hint_policy, MAX_HINT_ATTEMPTS

FEN = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"
BEST = "Qxf7#"
CLEAN = "Look at the weakest square in Black's camp."
LEAKY = "Just play Qxf7#."


def run(coro):
    return asyncio.run(coro)


def test_clean_hint_passes_untouched_with_one_attempt():
    out = run(enforce_hint_policy(CLEAN, FEN, BEST, revise=None))
    assert out.problem_markdown == CLEAN and out.attempts == 1 and not out.redacted


def test_leaky_hint_is_fixed_on_second_attempt():
    calls = []

    async def revise(text, leaked):
        calls.append(leaked)
        return CLEAN

    out = run(enforce_hint_policy(LEAKY, FEN, BEST, revise))
    assert out.problem_markdown == CLEAN and out.attempts == 2 and not out.redacted
    assert len(calls) == 1 and "Qxf7" in calls[0][0]


def test_loop_stops_at_the_cap_and_redacts():
    calls = []

    async def revise(text, leaked):
        calls.append(1)
        return LEAKY          # the optimizer never succeeds

    out = run(enforce_hint_policy(LEAKY, FEN, BEST, revise))
    assert out.attempts == MAX_HINT_ATTEMPTS == 3
    assert len(calls) == MAX_HINT_ATTEMPTS - 1       # original + 2 revisions, never more
    assert out.redacted and "Qxf7" not in out.problem_markdown


def test_no_reviser_means_redact_immediately():
    out = run(enforce_hint_policy(LEAKY, FEN, BEST, revise=None))
    assert out.redacted and out.attempts == 1 and "Qxf7" not in out.problem_markdown


def test_reviser_crash_falls_back_to_redaction():
    async def revise(text, leaked):
        raise RuntimeError("Azure unavailable")

    out = run(enforce_hint_policy(LEAKY, FEN, BEST, revise))
    assert out.redacted and "Qxf7" not in out.problem_markdown


def test_a_leaking_hint_is_never_returned():
    async def revise(text, leaked):
        return "Try h5f7!"     # leaks in UCI form instead

    out = run(enforce_hint_policy(LEAKY, FEN, BEST, revise))
    assert "h5f7" not in out.problem_markdown and "Qxf7" not in out.problem_markdown
