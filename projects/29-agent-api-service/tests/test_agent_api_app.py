"""End-to-end tests for the Milestone 40 Flask API, via Flask's own
`test_client()` -- the same real-request-through-real-routing approach
Milestones 3/19/25 already established in this repo (no mocked routing, no
calling view functions directly).

A single module-scoped pair of real tools (`CalculatorTool`, `RagQueryTool`)
is built once and injected into `create_app()` for every test, mirroring
Milestone 25's `shared_engines` fixture discipline -- `RagQueryTool` builds
the real Milestone 25 RAG API in its constructor and must not be rebuilt
once per test.
"""
from __future__ import annotations

import io
import json

import pytest
from agent_api_app import create_app
from conversational_api_access import CalculatorTool, MultiToolPlanner, RagQueryTool


@pytest.fixture(scope="module")
def shared_tools():
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }


@pytest.fixture
def client(shared_tools):
    app = create_app(tools=dict(shared_tools))
    app.testing = True
    return app.test_client()


class FakeClock:
    """Same injectable-clock pattern Milestone 12's `RateLimiter` tests and
    Milestone 25's `test_app.py` already establish."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


@pytest.fixture
def rate_limited_client(shared_tools):
    clock = FakeClock()
    app = create_app(
        tools=dict(shared_tools),
        rate_limit_max_requests=2,
        rate_limit_window_seconds=10.0,
        rate_limit_clock=clock,
    )
    app.testing = True
    with app.test_client() as c:
        yield c, clock


def _log_records(stream: io.StringIO) -> list[dict]:
    lines = [line for line in stream.getvalue().splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


# ---------------------------------------------------------------------------
# /health
# ---------------------------------------------------------------------------


def test_health_reports_ok_with_zero_active_sessions_on_a_fresh_app(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "ok"
    assert body["active_sessions"] == 0


def test_health_counts_live_sessions(client) -> None:
    client.post("/sessions")
    client.post("/sessions")
    response = client.get("/health")
    assert response.get_json()["active_sessions"] == 2


def test_health_reports_503_when_tool_construction_fails(monkeypatch) -> None:
    import agent_api_app

    def _boom():
        raise RuntimeError("simulated tool build failure")

    monkeypatch.setattr(agent_api_app, "_default_tools", _boom)
    app = agent_api_app.create_app()  # no tools injected -> hits _default_tools()
    app.testing = True
    response = app.test_client().get("/health")
    assert response.status_code == 503
    assert "simulated tool build failure" in response.get_json()["error"]


# ---------------------------------------------------------------------------
# POST /sessions, GET /sessions/<id>, DELETE /sessions/<id>
# ---------------------------------------------------------------------------


def test_create_session_returns_a_session_id(client) -> None:
    response = client.post("/sessions")
    assert response.status_code == 201
    body = response.get_json()
    assert isinstance(body["session_id"], str) and body["session_id"]


def test_create_session_twice_returns_different_ids(client) -> None:
    first = client.post("/sessions").get_json()["session_id"]
    second = client.post("/sessions").get_json()["session_id"]
    assert first != second


def test_get_session_on_a_fresh_session_has_no_turns(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.get(f"/sessions/{session_id}")
    assert response.status_code == 200
    body = response.get_json()
    assert body["turn_count"] == 0
    assert body["turns"] == []
    assert body["last_numeric_result"] is None
    assert body["last_topic_question"] is None


def test_get_unknown_session_is_404(client) -> None:
    response = client.get("/sessions/does-not-exist")
    assert response.status_code == 404
    assert response.get_json()["error"] == "unknown session_id"


def test_delete_session_then_get_is_404(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    delete_response = client.delete(f"/sessions/{session_id}")
    assert delete_response.status_code == 204

    get_response = client.get(f"/sessions/{session_id}")
    assert get_response.status_code == 404


def test_delete_unknown_session_is_404(client) -> None:
    response = client.delete("/sessions/does-not-exist")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# POST /sessions/<id>/messages -- single turn
# ---------------------------------------------------------------------------


def test_calculator_message_returns_grounded_reply_and_one_trace_event(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(f"/sessions/{session_id}/messages", json={"message": "what is 9 + 1"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["session_id"] == session_id
    assert body["turn"]["final_reply"] == "9 + 1 = 10"
    assert body["turn"]["tool_name"] == "calculate"
    assert len(body["trace"]) == 1
    assert body["trace"][0]["inputs"]["tool_name"] == "calculate"


def test_knowledge_base_message_routes_to_the_rag_tool(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(
        f"/sessions/{session_id}/messages", json={"message": "What is overfitting?"}
    )
    assert response.status_code == 200
    body = response.get_json()
    assert body["turn"]["tool_name"] == "query_knowledge_base"
    assert len(body["trace"]) == 1
    assert body["trace"][0]["inputs"]["tool_name"] == "query_knowledge_base"


def test_small_talk_message_uses_no_tool_and_produces_no_trace_events(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(f"/sessions/{session_id}/messages", json={"message": "hello"})
    body = response.get_json()
    assert body["turn"]["tool_name"] is None
    assert body["trace"] == []


# ---------------------------------------------------------------------------
# POST /sessions/<id>/messages -- multi-turn memory, the point of Milestone 37
# ---------------------------------------------------------------------------


def test_multi_turn_conversation_resolves_that_reference_across_requests(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]

    first = client.post(f"/sessions/{session_id}/messages", json={"message": "what is 6 + 4"})
    assert first.get_json()["turn"]["final_reply"] == "6 + 4 = 10"

    second = client.post(f"/sessions/{session_id}/messages", json={"message": "multiply that by 3"})
    second_body = second.get_json()
    assert second_body["turn"]["resolved_message"] == "(10.0) * (3)"
    assert second_body["turn"]["numeric_result"] == 30.0
    assert second_body["turn"]["was_reference_resolved"] is True

    history = client.get(f"/sessions/{session_id}").get_json()
    assert history["turn_count"] == 2
    assert history["last_numeric_result"] == 30.0


def test_two_sessions_do_not_share_conversational_memory(client) -> None:
    session_a = client.post("/sessions").get_json()["session_id"]
    session_b = client.post("/sessions").get_json()["session_id"]

    client.post(f"/sessions/{session_a}/messages", json={"message": "what is 5 + 5"})

    response = client.post(
        f"/sessions/{session_b}/messages", json={"message": "multiply that by 2"}
    )
    assert "don't have a previous calculation result" in response.get_json()["turn"]["final_reply"]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_message_to_unknown_session_is_404(client) -> None:
    response = client.post("/sessions/does-not-exist/messages", json={"message": "hi"})
    assert response.status_code == 404


def test_blank_message_is_422(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(f"/sessions/{session_id}/messages", json={"message": "   "})
    assert response.status_code == 422
    assert response.get_json()["error"] == "validation failed"


def test_missing_message_field_is_422(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(f"/sessions/{session_id}/messages", json={})
    assert response.status_code == 422


def test_oversized_message_is_422(client) -> None:
    from agent_api_schemas import MAX_MESSAGE_LENGTH

    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(
        f"/sessions/{session_id}/messages",
        json={"message": "x" * (MAX_MESSAGE_LENGTH + 1)},
    )
    assert response.status_code == 422


def test_non_json_body_is_400(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(
        f"/sessions/{session_id}/messages", data="not json", content_type="text/plain"
    )
    assert response.status_code == 400


def test_non_object_json_body_is_422(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    response = client.post(f"/sessions/{session_id}/messages", json=["not", "an", "object"])
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Hardening: rate limiting, request size, headers, logging
# ---------------------------------------------------------------------------


def test_rate_limit_exceeded_returns_429_with_retry_after(rate_limited_client) -> None:
    client, _clock = rate_limited_client
    client.post("/sessions")
    client.post("/sessions")
    response = client.post("/sessions")
    assert response.status_code == 429
    body = response.get_json()
    assert body["error"] == "rate limit exceeded"
    assert "Retry-After" in response.headers
    assert response.headers["X-RateLimit-Remaining"] == "0"


def test_rate_limit_resets_after_the_window_advances(rate_limited_client) -> None:
    client, clock = rate_limited_client
    client.post("/sessions")
    client.post("/sessions")
    assert client.post("/sessions").status_code == 429

    clock.advance(11.0)
    assert client.post("/sessions").status_code == 201


def test_oversized_body_is_413(client) -> None:
    session_id = client.post("/sessions").get_json()["session_id"]
    huge_payload = json.dumps({"message": "x" * 2_000_000})
    response = client.post(
        f"/sessions/{session_id}/messages",
        data=huge_payload,
        content_type="application/json",
    )
    assert response.status_code == 413


def test_every_response_carries_a_request_id_header(client) -> None:
    response = client.get("/health")
    assert response.headers.get("X-Request-ID")


def test_session_routes_carry_rate_limit_headers(client) -> None:
    response = client.post("/sessions")
    assert "X-RateLimit-Limit" in response.headers
    assert "X-RateLimit-Remaining" in response.headers


def test_structured_logs_never_contain_the_raw_message_or_reply_text(shared_tools) -> None:
    log_stream = io.StringIO()
    app = create_app(tools=dict(shared_tools), log_stream=log_stream)
    app.testing = True
    client = app.test_client()

    session_id = client.post("/sessions").get_json()["session_id"]
    canary_message = "what is 999 + 1 SENTINEL_CANARY_VALUE"
    client.post(f"/sessions/{session_id}/messages", json={"message": canary_message})

    records = _log_records(log_stream)
    assert any(r.get("event") == "message_answered" for r in records)
    raw_log_text = log_stream.getvalue()
    assert "SENTINEL_CANARY_VALUE" not in raw_log_text

    message_answered = next(r for r in records if r.get("event") == "message_answered")
    assert message_answered["tool_name"] == "calculate"
    assert message_answered["session_id"] == session_id
    assert "reply_length" in message_answered
    assert "trace_event_count" in message_answered
