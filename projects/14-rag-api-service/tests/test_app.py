"""End-to-end tests for the Milestone 25 Flask API, via Flask's own
`test_client()` -- the same real-request-through-real-routing approach
Milestones 3 and 19 already established in this repo (no mocked routing,
no calling view functions directly).

A single module-scoped pair of engines (Milestone 19's `RagPipeline` and
Milestone 21's `LangChainRagApp`) is built once and injected into
`create_app()` for every test that doesn't specifically need its own
(smaller-budget rate limiter / log stream) instance, mirroring Milestone
19's `tests/test_app.py` fixture discipline.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from app import create_app  # noqa: E402
from engine_access import RagPipeline, build_default_lcel  # noqa: E402


@pytest.fixture(scope="module")
def shared_engines():
    imperative = RagPipeline.build_default(db_path=":memory:")
    lcel = build_default_lcel(db_path=":memory:")
    yield imperative, lcel
    imperative.close()
    lcel.close()


@pytest.fixture
def client(shared_engines):
    imperative, lcel = shared_engines
    app = create_app(imperative_pipeline=imperative, lcel_app=lcel)
    app.testing = True
    return app.test_client()


class FakeClock:
    """A controllable clock for the rate limiter, mirroring Milestone 12's
    test helper pattern (duplicated per test file by convention in this
    repo)."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


@pytest.fixture
def rate_limited_client(shared_engines):
    imperative, lcel = shared_engines
    clock = FakeClock()
    app = create_app(
        imperative_pipeline=imperative,
        lcel_app=lcel,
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


# --- /health ----------------------------------------------------------------


def test_health_returns_ok_with_both_engines_once_ready(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "ok"
    assert sorted(body["engines"]) == ["imperative", "lcel"]


def test_health_is_exempt_from_rate_limiting(rate_limited_client):
    c, _clock = rate_limited_client
    for _ in range(5):
        resp = c.get("/health")
        assert resp.status_code == 200
        assert "X-RateLimit-Limit" not in resp.headers


# --- /query: imperative engine -----------------------------------------------


def test_query_default_engine_is_imperative(client):
    resp = client.post("/query", json={"question": "What is overfitting?"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["engine"] == "imperative"
    assert body["question"] == "What is overfitting?"
    assert isinstance(body["answer"], str) and body["answer"]
    assert isinstance(body["sources"], list) and body["sources"]
    assert "grounded" in body


def test_query_respects_n_results_on_imperative_engine(client):
    few = client.post(
        "/query", json={"question": "What is overfitting?", "n_results": 1, "engine": "imperative"}
    ).get_json()
    many = client.post(
        "/query", json={"question": "What is overfitting?", "n_results": 5, "engine": "imperative"}
    ).get_json()
    assert len(few["sources"]) <= len(many["sources"])


# --- /query: lcel engine ------------------------------------------------------


def test_query_lcel_engine_answers(client):
    resp = client.post("/query", json={"question": "What is overfitting?", "engine": "lcel"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["engine"] == "lcel"
    assert isinstance(body["answer"], str) and body["answer"]
    assert isinstance(body["sources"], list) and body["sources"]


def test_query_lcel_engine_ignores_n_results_without_erroring(client):
    """Documented behavior (see app.py module docstring): the LCEL engine's
    retriever has a fixed `k`, so a non-default `n_results` is accepted,
    not rejected, when paired with `engine="lcel"`."""
    resp = client.post(
        "/query", json={"question": "What is overfitting?", "n_results": 9, "engine": "lcel"}
    )
    assert resp.status_code == 200


def test_both_engines_answer_the_same_question_as_grounded(client):
    imperative = client.post(
        "/query", json={"question": "What is overfitting?", "engine": "imperative"}
    ).get_json()
    lcel = client.post(
        "/query", json={"question": "What is overfitting?", "engine": "lcel"}
    ).get_json()
    assert imperative["grounded"] is True
    assert lcel["grounded"] is True


# --- validation ---------------------------------------------------------------


def test_query_rejects_non_json_body(client):
    resp = client.post("/query", data=b"not json", content_type="text/plain")
    assert resp.status_code == 400


def test_query_rejects_non_object_json_body(client):
    resp = client.post("/query", json=["not", "an", "object"])
    assert resp.status_code == 422


def test_query_rejects_blank_question(client):
    resp = client.post("/query", json={"question": "   "})
    assert resp.status_code == 422
    body = resp.get_json()
    assert body["error"] == "validation failed"


def test_query_rejects_missing_question(client):
    resp = client.post("/query", json={})
    assert resp.status_code == 422


def test_query_rejects_unknown_engine(client):
    resp = client.post("/query", json={"question": "x", "engine": "gpt5"})
    assert resp.status_code == 422


def test_query_rejects_out_of_range_n_results(client):
    resp = client.post("/query", json={"question": "x", "n_results": 0})
    assert resp.status_code == 422


# --- rate limiting (Milestone 12 middleware, reused unchanged) ---------------


def test_query_responses_carry_rate_limit_headers(client):
    resp = client.post("/query", json={"question": "What is overfitting?"})
    assert resp.status_code == 200
    assert "X-RateLimit-Limit" in resp.headers
    assert "X-RateLimit-Remaining" in resp.headers


def test_requests_within_the_limit_all_succeed(rate_limited_client):
    c, _clock = rate_limited_client
    for i in range(2):
        resp = c.post("/query", json={"question": "What is overfitting?"})
        assert resp.status_code == 200, f"request {i + 1}/2 should have succeeded"
        assert resp.headers["X-RateLimit-Remaining"] == str(1 - i)


def test_the_request_over_the_limit_returns_429_with_retry_after(rate_limited_client):
    c, _clock = rate_limited_client
    for _ in range(2):
        assert c.post("/query", json={"question": "What is overfitting?"}).status_code == 200

    resp = c.post("/query", json={"question": "What is overfitting?"})
    assert resp.status_code == 429
    body = resp.get_json()
    assert body["error"] == "rate limit exceeded"
    assert "Retry-After" in resp.headers
    assert resp.headers["X-RateLimit-Remaining"] == "0"


def test_rate_limit_is_rejected_before_body_validation_runs(rate_limited_client):
    """Over-budget clients get 429, not 422, even with an invalid body --
    the rate limiter must be the very first thing checked, same invariant
    Milestone 12 proved for Milestone 3's API."""
    c, _clock = rate_limited_client
    for _ in range(2):
        assert c.post("/query", json={"question": "x"}).status_code == 200

    resp = c.post("/query", json={"question": "   "})  # would otherwise be 422
    assert resp.status_code == 429


def test_rate_limit_recovers_once_the_window_slides(rate_limited_client):
    c, clock = rate_limited_client
    for _ in range(2):
        assert c.post("/query", json={"question": "x"}).status_code == 200
    assert c.post("/query", json={"question": "x"}).status_code == 429

    clock.advance(10.1)
    assert c.post("/query", json={"question": "x"}).status_code == 200


def test_rate_limit_is_tracked_independently_per_client_ip(rate_limited_client):
    c, _clock = rate_limited_client
    for _ in range(2):
        resp = c.post(
            "/query",
            json={"question": "x"},
            environ_overrides={"REMOTE_ADDR": "10.0.0.1"},
        )
        assert resp.status_code == 200

    # 10.0.0.1 is now at budget; a different client IP must not be affected.
    resp = c.post(
        "/query",
        json={"question": "x"},
        environ_overrides={"REMOTE_ADDR": "10.0.0.2"},
    )
    assert resp.status_code == 200


# --- request-size limit (Flask/Werkzeug MAX_CONTENT_LENGTH) ------------------


def test_oversized_request_body_is_rejected_with_413(shared_engines):
    imperative, lcel = shared_engines
    app = create_app(imperative_pipeline=imperative, lcel_app=lcel, max_content_length=200)
    app.testing = True
    with app.test_client() as c:
        huge_question = "x" * 1000
        resp = c.post("/query", json={"question": huge_question})
        assert resp.status_code == 413
        body = resp.get_json()
        assert body["error"] == "request body too large"


# --- structured logging (Milestone 14 config, reused unchanged) -------------


def test_successful_query_emits_one_info_log_line_without_leaking_content(shared_engines):
    imperative, lcel = shared_engines
    stream = io.StringIO()
    app = create_app(imperative_pipeline=imperative, lcel_app=lcel, log_stream=stream)
    app.testing = True
    with app.test_client() as c:
        resp = c.post("/query", json={"question": "a secret proprietary question"})
        assert resp.status_code == 200

    records = _log_records(stream)
    query_logs = [r for r in records if r["event"] == "query_answered"]
    assert len(query_logs) == 1
    assert query_logs[0]["level"] == "INFO"
    assert query_logs[0]["engine"] == "imperative"
    assert "answer_length" in query_logs[0]
    # The raw question/answer text must never appear in the log output.
    full_log_text = stream.getvalue()
    assert "a secret proprietary question" not in full_log_text

    request_logs = [r for r in records if r["event"] == "request"]
    assert len(request_logs) == 1
    assert request_logs[0]["status_code"] == 200
    assert "request_id" in request_logs[0]


def test_validation_failure_emits_warning_level_request_log(shared_engines):
    imperative, lcel = shared_engines
    stream = io.StringIO()
    app = create_app(imperative_pipeline=imperative, lcel_app=lcel, log_stream=stream)
    app.testing = True
    with app.test_client() as c:
        resp = c.post("/query", json={"question": ""})
        assert resp.status_code == 422

    records = _log_records(stream)
    request_logs = [r for r in records if r["event"] == "request"]
    assert len(request_logs) == 1
    assert request_logs[0]["level"] == "WARNING"
    assert request_logs[0]["status_code"] == 422


def test_response_carries_x_request_id_header_matching_the_log_line(shared_engines):
    imperative, lcel = shared_engines
    stream = io.StringIO()
    app = create_app(imperative_pipeline=imperative, lcel_app=lcel, log_stream=stream)
    app.testing = True
    with app.test_client() as c:
        resp = c.get("/health")

    request_id_header = resp.headers["X-Request-ID"]
    records = _log_records(stream)
    assert any(r.get("request_id") == request_id_header for r in records)
