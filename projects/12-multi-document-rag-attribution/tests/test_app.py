"""End-to-end tests for the Flask `/health` and `/query` API, via Flask's
own `test_client()` -- same real-request-through-real-routing approach
Milestone 3 and Milestone 19 already established for this repo's other
APIs (no mocked routing, no calling view functions directly).

A single module-scoped `MultiDocRagPipeline` is built once and injected
into `create_app()` for every test in this file, the same sharing
convention Milestone 19's `tests/test_app.py` uses.
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from app import create_app  # noqa: E402
from multi_doc_pipeline import MultiDocRagPipeline  # noqa: E402
from pipeline_access import MULTI_DOC_EVAL_QUERIES  # noqa: E402


@pytest.fixture(scope="module")
def shared_pipeline():
    rag = MultiDocRagPipeline.build_default(db_path=":memory:")
    yield rag
    rag.close()


@pytest.fixture
def client(shared_pipeline):
    app = create_app(pipeline=shared_pipeline)
    app.testing = True
    return app.test_client()


def test_health_returns_ok_once_index_is_built(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_query_returns_attributed_answer_for_real_question(client):
    response = client.post("/query", json={"question": "What is overfitting?"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["question"] == "What is overfitting?"
    assert body["answer"]
    assert body["backend"] == "extractive_tfidf_attributed"
    assert isinstance(body["grounded"], bool)
    assert isinstance(body["document_count"], int)
    assert isinstance(body["is_multi_document"], bool)
    assert body["document_count"] == len(body["sources"])


def test_query_sources_are_structured_per_document_attribution_objects(client):
    response = client.post("/query", json={"question": "What is overfitting?"})
    body = response.get_json()
    assert body["sources"], "expected at least one attributed source"
    for source in body["sources"]:
        assert set(source.keys()) == {
            "doc_id",
            "title",
            "sentences",
            "sentence_count",
            "top_relevance",
            "mean_relevance",
        }
        assert source["sentence_count"] == len(source["sentences"])


def test_query_on_cross_document_question_reports_multi_document_true(client):
    cross_cutting_query = MULTI_DOC_EVAL_QUERIES[0].query
    response = client.post("/query", json={"question": cross_cutting_query})
    assert response.status_code == 200
    body = response.get_json()
    assert body["is_multi_document"] is True
    assert body["document_count"] >= 2
    doc_ids = {source["doc_id"] for source in body["sources"]}
    assert len(doc_ids) == body["document_count"]


def test_query_respects_n_results_override(client):
    response = client.post(
        "/query", json={"question": "What is overfitting?", "n_results": 1}
    )
    assert response.status_code == 200
    body = response.get_json()
    # One retrieved chunk can only ever attribute to a single document.
    assert body["document_count"] <= 1
    assert body["is_multi_document"] is False


def test_query_rejects_missing_question_field(client):
    response = client.post("/query", json={})
    assert response.status_code == 422
    body = response.get_json()
    assert body["error"] == "validation failed"
    assert any(d["field"] == "question" for d in body["details"])


def test_query_rejects_blank_question(client):
    response = client.post("/query", json={"question": "   "})
    assert response.status_code == 422


def test_query_rejects_oversized_question(client):
    response = client.post("/query", json={"question": "a" * 3000})
    assert response.status_code == 422


def test_query_rejects_out_of_range_n_results(client):
    response = client.post(
        "/query", json={"question": "What is overfitting?", "n_results": 0}
    )
    assert response.status_code == 422

    response = client.post(
        "/query", json={"question": "What is overfitting?", "n_results": 999}
    )
    assert response.status_code == 422


def test_query_rejects_non_json_body(client):
    response = client.post("/query", data="not json", content_type="text/plain")
    assert response.status_code == 400


def test_query_rejects_json_array_body(client):
    response = client.post("/query", json=["not", "an", "object"])
    assert response.status_code == 422


def test_health_reports_not_ready_for_an_unbuilt_pipeline_instance():
    # Same real, non-mocked route to the defensive not-ready branch of
    # /health that Milestone 19's test_app.py uses: empty but genuinely
    # constructed collection, not a faked one.
    empty_pipeline = MultiDocRagPipeline.build_default(db_path=":memory:")
    inner = empty_pipeline._pipeline  # noqa: SLF001
    client_ = inner._client  # noqa: SLF001
    dim = inner._collection.dim  # noqa: SLF001
    name = inner._collection.name  # noqa: SLF001
    client_.delete_collection(name)
    inner._collection = client_.get_or_create_collection(name, dim=dim)  # noqa: SLF001

    app = create_app(pipeline=empty_pipeline)
    app.testing = True
    test_client = app.test_client()

    response = test_client.get("/health")
    assert response.status_code == 503
    assert response.get_json() == {"status": "not_ready"}
    empty_pipeline.close()
