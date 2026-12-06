"""Runs the REAL Agents SDK Runner (guardrail wiring, tripwire exception, session handling)
with a scripted fake model in place of Azure. No network calls."""
import asyncio
import json

import pytest
from agents import Model, ModelResponse, Usage, Runner, SQLiteSession, InputGuardrailTripwireTriggered
from openai.types.responses import ResponseOutputMessage, ResponseOutputText

import main

FEN = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"


class ScriptedModel(Model):
    """Returns canned text and records how many times it was called."""
    def __init__(self, text):
        self.text, self.calls = text, 0

    async def get_response(self, *args, **kwargs):
        self.calls += 1
        msg = ResponseOutputMessage(
            id="m1", type="message", role="assistant", status="completed",
            content=[ResponseOutputText(type="output_text", text=self.text, annotations=[])])
        return ModelResponse(output=[msg], usage=Usage(), response_id=None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def message(question):
    return (f"[Current Board State Viewed by Player]\n- FEN: {FEN}\n- Move Step: 4\n"
            f"- Active Puzzle Context: None\n\nPlayer Request: {question}")


@pytest.fixture
def models(monkeypatch):
    def install(is_chess):
        classifier = ScriptedModel(json.dumps({"is_chess_related": is_chess, "reasoning": "scripted"}))
        coach = ScriptedModel("Consider king safety first.")
        monkeypatch.setattr(main.topic_guardrail_agent, "model", classifier)
        monkeypatch.setattr(main.interactive_coach_orchestrator, "model", coach)
        return classifier, coach
    return install


def test_off_topic_trips_the_real_guardrail_before_the_coach_runs(models, tmp_path):
    classifier, coach = models(is_chess=False)
    session = SQLiteSession("s_off", str(tmp_path / "mem.db"))
    with pytest.raises(InputGuardrailTripwireTriggered):
        asyncio.run(Runner.run(main.interactive_coach_orchestrator, message("What's the capital of France?"), session=session))
    assert classifier.calls == 1
    assert coach.calls == 0          # run_in_parallel=False: the coach never spent tokens


def test_on_topic_passes_the_real_guardrail_and_reaches_the_coach(models, tmp_path):
    classifier, coach = models(is_chess=True)
    session = SQLiteSession("s_on", str(tmp_path / "mem.db"))
    result = asyncio.run(Runner.run(main.interactive_coach_orchestrator, message("Hint please"), session=session))
    assert result.final_output == "Consider king safety first." and coach.calls == 1


def test_endpoint_end_to_end_with_real_runner(models, tmp_path):
    from fastapi.testclient import TestClient
    classifier, coach = models(is_chess=False)
    body = {"session_id": "s_api", "question": "Write me a Python script.", "current_fen": FEN}
    data = TestClient(main.app).post("/api/ask-coach", json=body).json()
    assert data["reply"] == "Only chess-related questions, please." and coach.calls == 0
    assert "session=s_api" in (tmp_path / "flagged_messages.txt").read_text(encoding="utf-8")

    classifier2, coach2 = models(is_chess=True)
    ok = TestClient(main.app).post("/api/ask-coach", json={**body, "question": "Hint please"}).json()
    assert ok["reply"] == "Consider king safety first." and ok["answered_by"] == "Interactive Coach Orchestrator"
    # memory: the second turn is stored in the SQLite session for this id
    items = asyncio.run(SQLiteSession("s_api", "chess_coach_memory.db").get_items())
    assert any("Hint please" in str(i) for i in items)
