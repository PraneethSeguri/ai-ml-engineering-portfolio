"""Real end-to-end tests for `RagPipeline` itself -- nothing mocked:
Milestone 16's real corpus/chunker, Milestone 8's real embedder, Milestone
17's real SQLite-backed vector store, and Milestone 18's real extractive
generator, all wired together through this milestone's own `RagPipeline`
class rather than Milestone 18's lower-level `rag_pipeline.retrieve`/
`answer_question` functions (those are covered by that project's own
integration tests; this file tests *this* project's own new object).
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pipeline import DEFAULT_N_COMPONENTS, RagAnswer, RagPipeline  # noqa: E402

# Milestone 17's own 16-question hand-labeled eval set lives in that
# project's data/ directory; a handful are reused here (not re-labeled) as
# real, known-good sanity checks for this milestone's end-to-end wiring --
# not a re-run of Milestone 17's own retrieval-quality evaluation, which is
# that project's job (and will be formalized further by Milestone 20's
# dedicated RAG evaluation harness).
M07_ROOT = PROJECT_ROOT.parent / "07-vector-db-chunks"
sys.path.insert(0, str(M07_ROOT / "data"))
from eval_queries import EVAL_QUERIES  # noqa: E402


@pytest.fixture
def pipeline():
    rag = RagPipeline.build_default(db_path=":memory:")
    yield rag
    rag.close()


def test_build_default_produces_a_ready_pipeline(pipeline):
    assert pipeline.is_ready


def test_build_default_rejects_invalid_n_components():
    with pytest.raises(ValueError):
        RagPipeline.build_default(n_components=0)


def test_build_default_rejects_invalid_n_results():
    with pytest.raises(ValueError):
        RagPipeline.build_default(n_results=0)


def test_retrieve_rejects_empty_question(pipeline):
    with pytest.raises(ValueError):
        pipeline.retrieve("   ")


def test_retrieve_returns_expected_chunk_shape(pipeline):
    results = pipeline.retrieve("What is overfitting?", n_results=3)
    assert len(results) == 3
    for r in results:
        assert {"text", "source", "doc_id", "distance"} <= r.keys()
        assert isinstance(r["text"], str) and r["text"]
        # The exact bug Milestone 18 found and fixed: every built-in
        # document shares one Milestone 16 `source` metadata value
        # ("internal-notes"), so a correct citation must come from `title`,
        # not `source` -- assert it never regresses here either.
        assert r["source"] != "internal-notes"


def test_ask_returns_a_grounded_rag_answer(pipeline):
    result = pipeline.ask("What is overfitting?")
    assert isinstance(result, RagAnswer)
    assert result.question == "What is overfitting?"
    assert result.answer
    assert result.sources
    assert result.backend == "extractive_tfidf"
    assert result.context_chunks
    # Every cited sentence must actually be verbatim substring of some
    # retrieved chunk's text -- the real no-hallucination guarantee
    # extractive generation gives, re-checked here at the full pipeline
    # level (not just inside Milestone 18's own generator unit tests).
    all_context_text = " ".join(c["text"] for c in result.context_chunks)
    for sentence in result.supporting_sentences:
        assert sentence in all_context_text


def test_ask_respects_n_results_override(pipeline):
    result = pipeline.ask("What is overfitting?", n_results=1)
    assert len(result.context_chunks) == 1


def test_ask_on_irrelevant_question_is_not_falsely_grounded(pipeline):
    # A question with essentially zero vocabulary overlap with any of
    # Milestone 16's 5 documents (ML/overfitting/embeddings/RAG/chunking)
    # should not be confidently answered as if real supporting text were
    # found -- real honesty about retrieval limits, not papering over a
    # miss with a plausible-sounding fabricated answer.
    result = pipeline.ask("What is the best recipe for banana bread?")
    assert result.grounded is False or not result.supporting_sentences


def test_full_pipeline_meets_real_quality_bar_on_known_queries(pipeline):
    """Reuses a sample of Milestone 17's real hand-labeled eval queries as
    a real, non-circular smoke test: every one of these questions has a
    document in the corpus that actually answers it, so a healthy pipeline
    should ground its answer in a chunk from one of the labeled-relevant
    documents for (at least) the clear majority of them."""
    sample = EVAL_QUERIES[:10]
    grounded_in_relevant_doc = 0
    for eq in sample:
        result = pipeline.ask(eq.query, n_results=3)
        cited_doc_ids = {c["doc_id"] for c in result.context_chunks}
        if cited_doc_ids & eq.relevant_doc_ids:
            grounded_in_relevant_doc += 1
    rate = grounded_in_relevant_doc / len(sample)
    assert rate >= 0.8, f"only {rate:.2f} of sampled queries retrieved a relevant document"


def test_default_n_components_matches_milestone_17s_tuned_value():
    # Documents, via a real assertion rather than just a comment, that this
    # project didn't silently drift from Milestone 17's own empirically
    # tuned default if that constant ever changes there without this one
    # being updated to match.
    assert DEFAULT_N_COMPONENTS == 16


def test_close_is_idempotent(pipeline):
    pipeline.close()
    pipeline.close()  # must not raise


def test_context_manager_closes_on_exit():
    with RagPipeline.build_default(db_path=":memory:") as rag:
        assert rag.is_ready
        rag.ask("What is overfitting?")
    # No assertion possible on a closed sqlite3 connection without touching
    # private state; this test's real value is that __exit__ runs without
    # raising for a pipeline that was actually used.
