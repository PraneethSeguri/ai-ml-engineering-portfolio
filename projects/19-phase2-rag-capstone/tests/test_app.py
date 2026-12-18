"""End-to-end tests for the Milestone 30 capstone Flask API, via Flask's
own `test_client()` -- the same real-request-through-real-routing
approach Milestones 3/19/25 already established in this repo.

A single module-scoped `CapstoneRagPipeline` is built once (it owns a
real SQS-emulator server thread) and injected into `create_app()` for
every test, mirroring `projects/14-rag-api-service/tests/test_app.py`'s
own fixture discipline.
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
from capstone_pipeline import CapstoneRagPipeline  # noqa: E402


@pytest.fixture(scope="module")
def shared_pipeline():
    pipeline = CapstoneRagPipeline.build_default()
    yield pipeline
    pipeline.close()


@pytest.fixture
def app(shared_pipeline):
    shared_pipeline._cache.clear()  # noqa: SLF001
    log_stream = io.StringIO()
    flask_app = create_app(
        pipeline=shared_pipeline,
        rate_limit_max_requests=5,
        rate_limit_window_seconds=60.0,
        log_stream=log_stream,
    )
    flask_app.config["TESTING"] = True
    flask_app.config["_LOG_STREAM"] = log_stream
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


class TestHealth:
    def test_health_returns_ok_when_ready(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.get_json() == {"status": "ok", "collection_ready": True}

    def test_health_has_request_id_header(self, client):
        resp = client.get("/health")
        assert "X-Request-ID" in resp.headers


class TestQueryEndpoint:
    def test_query_answers_in_domain_question(self, client):
        resp = client.post("/query", json={"question": "What is overfitting?"})
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["refused"] is False
        assert body["sources"]
        assert "report" in body

    def test_query_refuses_out_of_domain_question(self, client):
        resp = client.post(
            "/query", json={"question": "What is the weather in Tokyo today?"}
        )
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["refused"] is True

    def test_query_rejects_blank_question_with_422(self, client):
        resp = client.post("/query", json={"question": "   "})
        assert resp.status_code == 422

    def test_query_rejects_non_json_body_with_400(self, client):
        resp = client.post(
            "/query", data="not json", content_type="text/plain"
        )
        assert resp.status_code == 400

    def test_query_rejects_out_of_range_n_results_with_422(self, client):
        resp = client.post(
            "/query", json={"question": "What is overfitting?", "n_results": 99}
        )
        assert resp.status_code == 422

    def test_query_logs_one_structured_line_without_leaking_question_text(self, app, client):
        client.post("/query", json={"question": "What is overfitting?"})
        logged = app.config["_LOG_STREAM"].getvalue()
        lines = [json.loads(line) for line in logged.strip().splitlines() if line.strip()]
        query_lines = [line for line in lines if line.get("event") == "query_answered"]
        assert query_lines
        assert "What is overfitting?" not in logged


class TestRateLimiting:
    def test_exceeding_the_limit_returns_429_with_retry_after(self, client):
        for _ in range(5):
            resp = client.post("/query", json={"question": "What is overfitting?"})
            assert resp.status_code == 200
        resp = client.post("/query", json={"question": "What is overfitting?"})
        assert resp.status_code == 429
        assert "Retry-After" in resp.headers


class TestIngestEndpoints:
    def test_ingest_then_process_makes_the_document_retrievable(self, client, shared_pipeline):
        resp = client.post(
            "/ingest",
            json={
                "doc_id": "api-test-doc-1",
                "title": "Batch Normalization Notes",
                "source": "api-test",
                "text": (
                    "Batch normalization normalizes a model's layer "
                    "inputs during training. It helps a model train "
                    "faster and can reduce overfitting on training data."
                ),
            },
        )
        assert resp.status_code == 202
        assert "message_id" in resp.get_json()

        process_resp = client.post("/ingest/process")
        assert process_resp.status_code == 200
        process_body = process_resp.get_json()
        assert "api-test-doc-1" in process_body["documents_ingested"]
        assert process_body["chunks_produced"] >= 1

        # The new chunk is now in the live vector index and genuinely
        # retrievable via the real retrieval step -- checked directly
        # (bypassing the guardrail layer) the same honest way this
        # project's `test_capstone_pipeline.py` documents the real,
        # separate "does the guardrail layer also let a query about it
        # through" question, which depends on how much of the new
        # document's vocabulary overlaps words the cold-start embedder
        # already knew (see that test module's "Known limitations" test).
        retrieved = shared_pipeline._guarded._pipeline.retrieve(  # noqa: SLF001
            "What does batch normalization do during training?"
        )
        assert any(r["source"] == "Batch Normalization Notes" for r in retrieved)

    def test_ingest_rejects_missing_field_with_422(self, client):
        resp = client.post(
            "/ingest", json={"doc_id": "x", "title": "x", "source": "x"}
        )
        assert resp.status_code == 422

    def test_ingest_rejects_oversized_text_with_422(self, client):
        resp = client.post(
            "/ingest",
            json={
                "doc_id": "too-big",
                "title": "too big",
                "source": "test",
                "text": "x" * 60_000,
            },
        )
        assert resp.status_code == 422


class TestStatsEndpoint:
    def test_stats_reflects_real_cache_and_pipeline_counters(self, client):
        client.post("/query", json={"question": "What is a vector database?"})
        client.post("/query", json={"question": "What is a vector database?"})
        resp = client.get("/stats")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["pipeline"]["cache_hits"] >= 1
        assert body["cache"]["hits"] >= 1
