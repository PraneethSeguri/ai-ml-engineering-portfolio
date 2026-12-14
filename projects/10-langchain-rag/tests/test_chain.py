"""Real, end-to-end tests for the full LCEL `rag_chain` and `build_default()`
-- the real Milestone 16 corpus, a real freshly-fitted Milestone 8 embedder,
a real Milestone 17 SQLite-backed collection, and the real Milestone 18
extractive generator, composed with the real `|` pipe operator. Mirrors
Milestone 19's own `test_pipeline.py` structure and reuses the same 16
hand-labeled eval queries so the two projects' quality bars are directly
comparable.
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

M07_ROOT = PROJECT_ROOT.parent / "07-vector-db-chunks"
sys.path.insert(0, str(M07_ROOT / "data"))

from chain import LangChainRagApp, build_default  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from llm import AIMessage  # noqa: E402


@pytest.fixture
def app():
    application = build_default()
    yield application
    application.close()


def test_build_default_returns_langchain_rag_app(app):
    assert isinstance(app, LangChainRagApp)


def test_rejects_invalid_n_components():
    with pytest.raises(ValueError):
        build_default(n_components=0)


def test_rejects_invalid_k():
    with pytest.raises(ValueError):
        build_default(k=0)


def test_rag_chain_invoke_returns_ai_message(app):
    message = app.rag_chain.invoke("What is overfitting?")
    assert isinstance(message, AIMessage)


def test_ask_returns_ragpipeline_shaped_dict(app):
    result = app.ask("What is overfitting?")
    for key in ("question", "answer", "sources", "supporting_sentences", "grounded", "context_chunks"):
        assert key in result


def test_ask_rejects_empty_question(app):
    with pytest.raises(ValueError):
        app.ask("")


def test_answer_is_grounded_in_real_retrieved_text_no_hallucination(app):
    """Re-verifies Milestone 18/19's no-hallucination invariant holds for
    this project's own LCEL-composed chain, not assumed to carry over."""
    result = app.ask("What is overfitting?")
    full_context = " ".join(c["text"] for c in result["context_chunks"])
    for sentence in result["supporting_sentences"]:
        assert sentence.strip() in full_context


def test_context_manager_closes_client():
    with build_default() as app:
        result = app.ask("What is RAG?")
        assert result["answer"]
    # No assertion possible on the closed sqlite3 connection without
    # reaching into private state; this test's real value is that __exit__
    # runs without raising.


def test_quality_bar_matches_milestone_19s_real_measured_result(app):
    """Real quality-bar test against Milestone 17's real 16 hand-labeled
    eval queries -- same floor Milestone 19's own test suite asserts
    (`>=0.8` grounded-in-relevant-document rate), proving the LCEL rebuild
    did not silently regress retrieval+generation quality versus the
    imperative Milestone 19 pipeline it was built to match."""
    hits = 0
    for eq in EVAL_QUERIES:
        result = app.ask(eq.query)
        cited_doc_ids = {c["doc_id"] for c in result["context_chunks"] if c.get("doc_id")}
        if cited_doc_ids & eq.relevant_doc_ids:
            hits += 1
    rate = hits / len(EVAL_QUERIES)
    assert rate >= 0.8, f"grounded-in-relevant-doc rate {rate} fell below the 0.8 floor"


def test_determinism_same_question_twice_gives_same_answer(app):
    first = app.ask("What is RAG?")
    second = app.ask("What is RAG?")
    assert first["answer"] == second["answer"]
    assert first["sources"] == second["sources"]
