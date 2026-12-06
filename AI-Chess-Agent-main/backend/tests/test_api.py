"""API-level tests. Azure is never called: Runner.run is replaced by a fake that behaves like the agents."""
import json
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from agents import InputGuardrailTripwireTriggered

import main
from main import CoachingResponse, PuzzleCoaching, HintRevision, TopicCheck
from conftest import needs_stockfish

SCHOLARS_MATE = "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7#"
OPERA_GAME = ("1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 8. Nc3 c6 "
              "9. Bg5 b5 10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 14. Rd1 Qe6 "
              "15. Bxd7+ Nxd7 16. Qb8+ Nxb8 17. Rd8# 1-0")
FEN_BEFORE_MATE = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"


@pytest.fixture
def client():
    return TestClient(main.app)


class FakeAgents:
    """Stands in for the Azure-backed agents. `leak_mode` controls what the analysis hints contain."""

    def __init__(self, leak_mode="clean", skip_designer_first=False, reviser_fixes=True):
        self.leak_mode, self.reviser_fixes, self.skip_designer_first = leak_mode, reviser_fixes, skip_designer_first
        self.orchestrator_calls = 0
        self.reviser_calls = 0

    async def run(self, agent, prompt, **kwargs):
        if agent is main.analysis_orchestrator:
            self.orchestrator_calls += 1
            main.CURRENT_RUN_TOOL_LOG.append("Game Analyst -> evaluate_fen_with_stockfish_tool")
            if not (self.skip_designer_first and self.orchestrator_calls == 1):
                main.CURRENT_RUN_TOOL_LOG.append("Puzzle Designer -> log_training_theme_tool (Fork)")
            white_part, _, black_part = prompt.partition("Black's validated mistakes")
            def puzzles(part):
                out = []
                for best in re.findall(r"'best_move': '([^']+)'", part):
                    hint = f"Think about a better idea. The answer is {best}." if self.leak_mode == "leaky" \
                        else "Look for the most forcing option."
                    out.append(PuzzleCoaching(problem_markdown=hint, solution_markdown=f"Best was **{best}**."))
                return out
            return SimpleNamespace(final_output=CoachingResponse(
                overview_markdown="Overview.", white_puzzles=puzzles(white_part), black_puzzles=puzzles(black_part)))
        if agent is main.hint_reviser_agent:
            self.reviser_calls += 1
            text = "Look for the most forcing option." if self.reviser_fixes else "The answer is still " + re.search(
                r"Best move \(DO NOT reveal it\): (\S+)", prompt).group(1)
            return SimpleNamespace(final_output=HintRevision(problem_markdown=text))
        raise AssertionError(f"unexpected agent {agent.name}")


# ---------------------------------------------------------------- /api/analyze: input guardrails
@pytest.mark.parametrize("pgn,code", [
    ("", "EMPTY_PGN"),
    ("hello there, what's the weather?", None),
    ("1. e4 e5 2. Ke5", "ILLEGAL_MOVE"),
])
def test_bad_pgn_is_rejected_before_any_agent_runs(client, monkeypatch, pgn, code):
    async def must_not_run(*a, **k):
        raise AssertionError("an agent ran on invalid input")
    monkeypatch.setattr(main.Runner, "run", must_not_run)
    resp = client.post("/api/analyze", json={"pgn": pgn})
    assert resp.status_code == 400
    body = resp.json()["detail"]
    assert body["message"] and (code is None or body["code"] == code)


# ---------------------------------------------------------------- /api/analyze: full pipeline
@needs_stockfish
def test_analyze_happy_path_verifies_specialists_and_hints(client, monkeypatch):
    fake = FakeAgents()
    monkeypatch.setattr(main.Runner, "run", fake.run)
    data = client.post("/api/analyze", json={"pgn": OPERA_GAME}).json()
    assert data["specialists_verified"] == {"attempts": 1, "verified": True, "missing": []}
    assert data["overview"] == "Overview."
    puzzles = data["white_blunders"] + data["black_blunders"]
    assert puzzles and all(p["problem_markdown"] and p["solution_markdown"] for p in puzzles)
    assert all(p["hint_attempts"] == 1 and not p["hint_redacted"] for p in puzzles)
    assert any(t.startswith("Game Analyst ->") for t in data["agent_trace"])
    assert any(t.startswith("Puzzle Designer ->") for t in data["agent_trace"])
    assert fake.reviser_calls == 0


@needs_stockfish
def test_leaky_hint_is_revised_by_the_loop(client, monkeypatch):
    fake = FakeAgents(leak_mode="leaky", reviser_fixes=True)
    monkeypatch.setattr(main.Runner, "run", fake.run)
    data = client.post("/api/analyze", json={"pgn": OPERA_GAME}).json()
    puzzles = data["white_blunders"] + data["black_blunders"]
    assert fake.reviser_calls == len(puzzles) > 0
    for p in puzzles:
        assert p["hint_attempts"] == 2 and not p["hint_redacted"]
        assert p["best_move"].rstrip("+#") not in p["problem_markdown"]
    assert any("Hint Guardrail" in t for t in data["agent_trace"])


@needs_stockfish
def test_stubborn_leak_is_capped_then_redacted(client, monkeypatch):
    fake = FakeAgents(leak_mode="leaky", reviser_fixes=False)
    monkeypatch.setattr(main.Runner, "run", fake.run)
    data = client.post("/api/analyze", json={"pgn": OPERA_GAME}).json()
    puzzles = data["white_blunders"] + data["black_blunders"]
    for p in puzzles:
        assert p["hint_attempts"] == 3 and p["hint_redacted"]                    # cap reached
        assert p["best_move"].rstrip("+#") not in p["problem_markdown"]            # never shown
    assert fake.reviser_calls == 2 * len(puzzles)                                # exactly cap-1 each


@needs_stockfish
def test_skipped_specialist_triggers_a_code_level_retry(client, monkeypatch):
    fake = FakeAgents(skip_designer_first=True)
    monkeypatch.setattr(main.Runner, "run", fake.run)
    data = client.post("/api/analyze", json={"pgn": OPERA_GAME}).json()
    assert fake.orchestrator_calls == 2
    assert data["specialists_verified"]["verified"] and data["specialists_verified"]["attempts"] == 2
    assert any(t.startswith("Enforcement ->") for t in data["agent_trace"])


@needs_stockfish
def test_agent_outage_returns_a_clean_502(client, monkeypatch):
    async def down(*a, **k):
        raise RuntimeError("Azure unreachable")
    monkeypatch.setattr(main.Runner, "run", down)
    resp = client.post("/api/analyze", json={"pgn": SCHOLARS_MATE})
    assert resp.status_code == 502 and "could not complete" in resp.json()["detail"]


@needs_stockfish
def test_memory_themes_from_earlier_games_reach_the_prompt(client, monkeypatch, isolated_cwd):
    (isolated_cwd / "training_log.txt").write_text(
        "[2026-12-01 10:00] White (Move 5): Fork\n[2026-12-02 10:00] Black (Move 9): Fork\n", encoding="utf-8")
    fake = FakeAgents()
    seen = {}
    orig = fake.run
    async def spy(agent, prompt, **kw):
        if agent is main.analysis_orchestrator:
            seen["prompt"] = prompt
        return await orig(agent, prompt, **kw)
    monkeypatch.setattr(main.Runner, "run", spy)
    data = client.post("/api/analyze", json={"pgn": OPERA_GAME}).json()
    assert "Fork (x2)" in seen["prompt"]
    assert data["recurring_themes_used"] == [{"theme": "Fork", "count": 2}]


# ---------------------------------------------------------------- /api/ask-coach
CHAT = {"session_id": "s1", "question": "Hint please", "current_fen": FEN_BEFORE_MATE,
        "move_label": "4. ...", "active_puzzle_info": "puzzle",
        "puzzle_best_move": "Qxf7#", "puzzle_fen": FEN_BEFORE_MATE, "solution_revealed": False}


def chat_runner(reply):
    async def run(agent, prompt, **kw):
        return SimpleNamespace(final_output=reply, last_agent=main.interactive_coach_orchestrator)
    return run


def test_off_topic_question_is_blocked_logged_and_traced(client, monkeypatch, isolated_cwd):
    class Trip(InputGuardrailTripwireTriggered):
        def __init__(self):
            pass
    async def run(*a, **k):
        raise Trip()
    monkeypatch.setattr(main.Runner, "run", run)
    data = client.post("/api/ask-coach", json={**CHAT, "question": "What's the capital of France?"}).json()
    assert data["reply"] == "Only chess-related questions, please."
    assert data["answered_by"] == "Chess Topic Guardrail"
    assert "Chess Topic Guardrail -> tripwire triggered" in data["agent_trace"]
    line = (isolated_cwd / "flagged_messages.txt").read_text(encoding="utf-8")
    assert "capital of France" in line and "session=s1" in line


@pytest.mark.parametrize("verdict,tripped", [(True, False), (False, True)])
def test_topic_guardrail_function_follows_the_classifier(monkeypatch, verdict, tripped):
    import asyncio
    seen = {}
    async def run(agent, text, **kw):
        seen["text"] = text
        return SimpleNamespace(final_output=TopicCheck(is_chess_related=verdict, reasoning="r"))
    monkeypatch.setattr(main.Runner, "run", run)
    wrapped = (f"[Current Board State Viewed by Player]\n- FEN: {FEN_BEFORE_MATE}\n\n"
               f"Player Request: write me a python script")
    out = asyncio.run(main.chess_topic_guardrail.guardrail_function(SimpleNamespace(context=None), None, wrapped))
    assert out.tripwire_triggered is tripped
    assert seen["text"] == "write me a python script"       # the classifier sees ONLY the player's request


def test_chat_hint_that_leaks_the_best_move_is_redacted(client, monkeypatch):
    monkeypatch.setattr(main.Runner, "run", chat_runner("Here is a hint: just play Qxf7# right away."))
    data = client.post("/api/ask-coach", json=CHAT).json()
    assert "Qxf7" not in data["reply"] and "[move hidden]" in data["reply"]
    assert any("redacted" in t for t in data["agent_trace"])


def test_chat_may_reveal_move_when_solution_is_revealed_or_answer_requested(client, monkeypatch):
    monkeypatch.setattr(main.Runner, "run", chat_runner("The answer is Qxf7#."))
    assert "Qxf7#" in client.post("/api/ask-coach", json={**CHAT, "solution_revealed": True}).json()["reply"]
    assert "Qxf7#" in client.post("/api/ask-coach", json={**CHAT, "question": "just tell me the answer"}).json()["reply"]


def test_chat_without_puzzle_context_is_untouched(client, monkeypatch):
    monkeypatch.setattr(main.Runner, "run", chat_runner("Castle early; Qxf7# is a common trap."))
    body = {k: v for k, v in CHAT.items() if not k.startswith("puzzle_")}
    assert "Qxf7#" in client.post("/api/ask-coach", json=body).json()["reply"]


@pytest.mark.parametrize("question", ["", "   ", "x" * 2000])
def test_bad_chat_input_rejected(client, monkeypatch, question):
    async def must_not_run(*a, **k):
        raise AssertionError("agent ran")
    monkeypatch.setattr(main.Runner, "run", must_not_run)
    assert client.post("/api/ask-coach", json={**CHAT, "question": question}).status_code == 400


def test_health_endpoint(client):
    body = client.get("/api/health").json()
    assert body["azure_configured"] is True and "stockfish" in body


def test_tracing_is_disabled():
    from agents.tracing import get_trace_provider
    assert get_trace_provider()._disabled is True
