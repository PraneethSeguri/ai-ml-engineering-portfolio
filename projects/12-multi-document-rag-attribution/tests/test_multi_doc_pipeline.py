"""Real end-to-end integration tests: build the actual Milestone 19 index
(Milestone 16's 5-document corpus -> Milestone 8 embedder -> Milestone 17
vector store) through `MultiDocRagPipeline.build_default()`, and run real
questions from both Milestone 17's single-document eval set and this
project's own multi-document eval set (`data/multi_doc_eval_queries.py`)
through it. Nothing here is mocked.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from multi_doc_pipeline import MultiDocRagPipeline  # noqa: E402
from pipeline_access import EVAL_QUERIES, MULTI_DOC_EVAL_QUERIES  # noqa: E402


@pytest.fixture(scope="module")
def pipeline():
    rag = MultiDocRagPipeline.build_default()
    yield rag
    rag.close()


def test_pipeline_is_ready_after_build(pipeline: MultiDocRagPipeline) -> None:
    assert pipeline.is_ready is True


def test_empty_question_raises(pipeline: MultiDocRagPipeline) -> None:
    with pytest.raises(ValueError):
        pipeline.ask("   ")


@pytest.mark.parametrize("eval_query", MULTI_DOC_EVAL_QUERIES, ids=lambda q: q.query[:40])
def test_cross_document_eval_queries_produce_multi_document_answers(
    pipeline: MultiDocRagPipeline, eval_query
) -> None:
    """The real claim this milestone makes: a genuinely cross-cutting
    question's *answer* -- not just its raw retrieval -- is grounded in
    more than one document, and the API-shaped response says so."""
    answer = pipeline.ask(eval_query.query)
    assert answer.grounded is True, f"expected grounded answer for: {eval_query.query!r}"
    assert answer.is_multi_document is True, (
        f"expected a multi-document answer for cross-cutting query "
        f"{eval_query.query!r}, got {answer.document_count} document(s): "
        f"{[a.doc_id for a in answer.attributions]}"
    )
    attributed_doc_ids = {a.doc_id for a in answer.attributions}
    overlap = attributed_doc_ids & set(eval_query.relevant_doc_ids)
    assert overlap, (
        f"none of the attributed documents {attributed_doc_ids} overlap with "
        f"the hand-labeled relevant documents {set(eval_query.relevant_doc_ids)} "
        f"for query {eval_query.query!r}"
    )


@pytest.mark.parametrize(
    "eval_query",
    [q for q in EVAL_QUERIES if len(q.relevant_doc_ids) == 1],
    ids=lambda q: q.query[:40],
)
def test_single_document_eval_queries_are_grounded(
    pipeline: MultiDocRagPipeline, eval_query
) -> None:
    """Negative-control style check: Milestone 17's single-document
    queries don't have to come back multi-document (some legitimately
    won't, since `n_results=5` can still surface only one truly relevant
    document), but they must still be grounded, real answers -- this
    project's higher default `n_results` must not break ordinary,
    single-document retrieval."""
    answer = pipeline.ask(eval_query.query)
    assert answer.grounded is True


def test_every_attributed_sentence_traces_back_to_a_retrieved_chunk(
    pipeline: MultiDocRagPipeline,
) -> None:
    """Same correctness property as the synthetic unit test, proven here
    against the real pipeline: every sentence in every attribution is
    literally present in the text of some chunk retrieved for that
    doc_id."""
    question = MULTI_DOC_EVAL_QUERIES[1].query
    context_chunks = pipeline._pipeline.retrieve(question, n_results=pipeline._n_results)
    text_by_doc_id: dict[str, list[str]] = {}
    for chunk in context_chunks:
        text_by_doc_id.setdefault(chunk["doc_id"], []).append(chunk["text"])

    answer = pipeline.ask(question)
    for attribution in answer.attributions:
        candidate_texts = text_by_doc_id.get(attribution.doc_id, [])
        for sentence in attribution.sentences:
            assert any(sentence in text for text in candidate_texts), (
                f"sentence {sentence!r} attributed to {attribution.doc_id} was "
                f"not found in any chunk retrieved for that document"
            )


def test_document_count_matches_number_of_distinct_attributed_doc_ids(
    pipeline: MultiDocRagPipeline,
) -> None:
    for eval_query in MULTI_DOC_EVAL_QUERIES:
        answer = pipeline.ask(eval_query.query)
        assert answer.document_count == len({a.doc_id for a in answer.attributions})
