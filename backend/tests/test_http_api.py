"""HTTP layer with a fake agent. Skipped when FastAPI is not installed."""

import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.agent.models import AgentResult, Step  # noqa: E402
from app.ratelimit import SlidingWindowLimiter  # noqa: E402


def fake_run(question, on_step=None):
    step = Step("run_sql", "SELECT 1", True, row_count=1, elapsed_ms=2)
    if on_step:
        on_step(step)
    return AgentResult("ok", "One.", [step], "SELECT 1", ["n"], [[1]], provider="fake", llm_calls=2)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "_run", fake_run)
    monkeypatch.setattr(main, "_limiter", lambda: SlidingWindowLimiter(2, 3600))
    return TestClient(main.app)


def test_stream_sends_steps_then_done(client):
    r = client.post("/api/ask/stream", json={"question": "how many?"})
    assert r.status_code == 200
    events = [json.loads(line) for line in r.text.splitlines() if line]
    assert [e["type"] for e in events] == ["step", "done"]
    assert events[0]["tool"] == "run_sql" and events[1]["answer"] == "One." and events[1]["rows"] == [[1]]


def test_ask_returns_json(client):
    r = client.post("/api/ask", json={"question": "how many?"})
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_empty_and_long_questions_are_rejected(client):
    assert client.post("/api/ask", json={"question": ""}).status_code == 422
    assert client.post("/api/ask", json={"question": "x" * 501}).status_code == 422


def test_rate_limit_returns_429_with_retry_after(client):
    for _ in range(2):
        assert client.post("/api/ask", json={"question": "q"}).status_code == 200
    r = client.post("/api/ask", json={"question": "q"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_crash_in_agent_becomes_error_event(monkeypatch):
    def boom(question, on_step=None):
        raise RuntimeError("secret internal detail")

    monkeypatch.setattr(main, "_run", boom)
    monkeypatch.setattr(main, "_limiter", lambda: SlidingWindowLimiter(0, 3600))
    r = TestClient(main.app).post("/api/ask/stream", json={"question": "q"})
    events = [json.loads(line) for line in r.text.splitlines() if line]
    assert events[-1]["type"] == "error" and "secret" not in r.text


def test_home_page_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Ask Your Database" in r.text
