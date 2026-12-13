"""Tests for Milestone 20's RAG evaluation harness.

Covers both the harness's own arithmetic in isolation (synthetic, hand-
constructed `RagAnswer`s where the correct precision/recall/grounding score
is known in advance) and a real end-to-end run against the actual
`RagPipeline` built on Milestone 16's real corpus -- the same two-layer
testing discipline (unit tests on logic + integration tests on the real
assembled pipeline) every prior milestone in this repo has used.
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from eval_queries import EVAL_QUERIES, EvalQuery, all_corpus_doc_ids  # noqa: E402
from pipeline import RagAnswer, RagPipeline  # noqa: E402
from rag_eval_harness import (  # noqa: E402
    TITLE_TO_DOC_ID,
    AnswerAggregateResult,
    AnswerEvalResult,
    aggregate_answers,
    evaluate_answer,
    report_to_dict,
    run_harness,
)


def _answer(
    *,
    sources: list[str],
    supporting_sentences: list[str],
    context_chunks: list[dict],
    answer_text: str = "some answer [source]",
    grounded: bool = True,
) -> RagAnswer:
    return RagAnswer(
        question="q",
        answer=answer_text,
        sources=sources,
        supporting_sentences=supporting_sentences,
        grounded=grounded,
        context_chunks=context_chunks,
    )


# ---------------------------------------------------------------------------
# TITLE_TO_DOC_ID sanity
# ---------------------------------------------------------------------------


def test_every_doc_id_referenced_by_eval_queries_has_a_title_mapping():
    """Every doc_id Milestone 17's eval set ever treats as 'relevant' must
    be resolvable back from *some* real corpus title, or `evaluate_answer`
    could never score a perfect citation match for it even when the
    pipeline gets it exactly right."""
    doc_ids_with_titles = set(TITLE_TO_DOC_ID.values())
    assert all_corpus_doc_ids() <= doc_ids_with_titles


def test_title_to_doc_id_has_no_duplicate_titles_mapping_to_different_docs():
    # Every real built-in document has a distinct title; if that ever
    # stopped being true, citation resolution would become ambiguous.
    assert len(TITLE_TO_DOC_ID) == len(set(TITLE_TO_DOC_ID.values()))


def test_resolving_an_unrecognized_title_raises_loudly():
    eq = EvalQuery(query="q", relevant_doc_ids=frozenset({"doc-001"}))
    bad_answer = _answer(
        sources=["Some Title That Does Not Exist In The Corpus"],
        supporting_sentences=[],
        context_chunks=[],
    )
    with pytest.raises(KeyError):
        evaluate_answer(eq, bad_answer)


# ---------------------------------------------------------------------------
# evaluate_answer: synthetic, hand-computed cases
# ---------------------------------------------------------------------------


def test_perfect_single_source_citation_scores_precision_and_recall_1():
    eq = EvalQuery(query="q", relevant_doc_ids=frozenset({"doc-001"}))
    answer = _answer(
        sources=["What is Overfitting"],
        supporting_sentences=["Overfitting happens when a model learns noise."],
        context_chunks=[
            {
                "text": "Overfitting happens when a model learns noise.",
                "doc_id": "doc-001",
                "source": "What is Overfitting",
            }
        ],
    )
    result = evaluate_answer(eq, answer)
    assert result.citation_precision == 1.0
    assert result.citation_recall == 1.0
    assert result.fully_grounded is True
    assert result.non_empty_answer is True
    assert result.cited_doc_ids == frozenset({"doc-001"})


def test_citing_one_relevant_and_one_irrelevant_source_halves_precision():
    eq = EvalQuery(query="q", relevant_doc_ids=frozenset({"doc-001"}))
    answer = _answer(
        sources=["What is Overfitting", "Embeddings in Plain Language"],
        supporting_sentences=["Overfitting happens when a model learns noise."],
        context_chunks=[
            {
                "text": "Overfitting happens when a model learns noise.",
                "doc_id": "doc-001",
                "source": "What is Overfitting",
            }
        ],
    )
    result = evaluate_answer(eq, answer)
    assert result.citation_precision == 0.5
    assert result.citation_recall == 1.0  # the one relevant doc is still covered


def test_citing_only_irrelevant_sources_scores_zero_precision_and_recall():
    eq = EvalQuery(query="q", relevant_doc_ids=frozenset({"doc-001"}))
    answer = _answer(
        sources=["Embeddings in Plain Language"],
        supporting_sentences=["An embedding is a list of numbers."],
        context_chunks=[
            {
                "text": "An embedding is a list of numbers.",
                "doc_id": "doc-003",
                "source": "Embeddings in Plain Language",
            }
        ],
    )
    result = evaluate_answer(eq, answer)
    assert result.citation_precision == 0.0
    assert result.citation_recall == 0.0


def test_uncited_empty_answer_scores_zero_precision_and_is_flagged_non_empty_false():
    eq = EvalQuery(query="q", relevant_doc_ids=frozenset({"doc-001"}))
    answer = _answer(
        sources=[],
        supporting_sentences=[],
        context_chunks=[{"text": "irrelevant text", "doc_id": "doc-002", "source": "x"}],
        answer_text="",
        grounded=False,
    )
    result = evaluate_answer(eq, answer)
    assert result.citation_precision == 0.0
    assert result.citation_recall == 0.0
    assert result.non_empty_answer is False
    assert result.fully_grounded is False


def test_cross_cutting_query_with_two_relevant_docs_rewards_citing_both():
    eq = EvalQuery(
        query="q", relevant_doc_ids=frozenset({"doc-004", "doc-005"})
    )
    answer = _answer(
        sources=["Retrieval-Augmented Generation (RAG)", "Why Chunk Documents at All"],
        supporting_sentences=["RAG is a pattern.", "Chunking splits documents."],
        context_chunks=[
            {"text": "RAG is a pattern.", "doc_id": "doc-004", "source": "Retrieval-Augmented Generation (RAG)"},
            {"text": "Chunking splits documents.", "doc_id": "doc-005", "source": "Why Chunk Documents at All"},
        ],
    )
    result = evaluate_answer(eq, answer)
    assert result.citation_precision == 1.0
    assert result.citation_recall == 1.0


def test_hallucinated_supporting_sentence_is_never_fully_grounded():
    """A supporting sentence that is *not* a verbatim substring of the real
    retrieved context must fail groundedness, even if `answer.grounded` was
    (incorrectly) left `True` upstream -- this is the harness's own
    independent no-hallucination check, not a trust of the generator's own
    self-reported flag alone."""
    eq = EvalQuery(query="q", relevant_doc_ids=frozenset({"doc-001"}))
    answer = _answer(
        sources=["What is Overfitting"],
        supporting_sentences=["This sentence was never actually retrieved."],
        context_chunks=[
            {
                "text": "Overfitting happens when a model learns noise.",
                "doc_id": "doc-001",
                "source": "What is Overfitting",
            }
        ],
        grounded=True,
    )
    result = evaluate_answer(eq, answer)
    assert result.fully_grounded is False


# ---------------------------------------------------------------------------
# aggregate_answers
# ---------------------------------------------------------------------------


def test_aggregate_answers_rejects_empty_list():
    with pytest.raises(ValueError):
        aggregate_answers([])


def test_aggregate_answers_computes_correct_means_and_rates():
    results = [
        AnswerEvalResult(
            query="q1",
            relevant_doc_ids=frozenset({"doc-001"}),
            cited_doc_ids=frozenset({"doc-001"}),
            citation_precision=1.0,
            citation_recall=1.0,
            fully_grounded=True,
            non_empty_answer=True,
        ),
        AnswerEvalResult(
            query="q2",
            relevant_doc_ids=frozenset({"doc-002"}),
            cited_doc_ids=frozenset({"doc-003"}),
            citation_precision=0.0,
            citation_recall=0.0,
            fully_grounded=False,
            non_empty_answer=True,
        ),
    ]
    agg = aggregate_answers(results)
    assert isinstance(agg, AnswerAggregateResult)
    assert agg.num_queries == 2
    assert agg.mean_citation_precision == 0.5
    assert agg.mean_citation_recall == 0.5
    assert agg.citation_hit_rate == 0.5  # only q1's citation overlapped relevant docs
    assert agg.grounded_rate == 0.5
    assert agg.non_empty_answer_rate == 1.0


# ---------------------------------------------------------------------------
# Real, end-to-end integration: the actual harness against the actual pipeline
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pipeline():
    rag = RagPipeline.build_default(db_path=":memory:")
    yield rag
    rag.close()


def test_run_harness_returns_results_for_every_eval_query(pipeline):
    report = run_harness(pipeline)
    assert report.retrieval.num_queries == len(EVAL_QUERIES)
    assert report.answers.num_queries == len(EVAL_QUERIES)


def test_run_harness_meets_a_real_quality_bar_on_the_real_pipeline(pipeline):
    """The actual, measured quality bar this milestone's harness enforces
    against the real, already-built Milestone 19 pipeline -- not an
    assumption. If a future change to the embedder, chunker, or generator
    regresses answer grounding or citation quality, this test fails loudly
    instead of the regression going unnoticed."""
    report = run_harness(pipeline)
    assert report.answers.grounded_rate >= 0.8
    assert report.answers.citation_hit_rate >= 0.8
    assert report.answers.mean_citation_recall >= 0.8
    assert report.answers.non_empty_answer_rate == 1.0
    # Retrieval quality itself is Milestone 17's own already-enforced bar;
    # re-asserted here too since this harness is what a future RAG project
    # is meant to depend on for *both* halves of the check.
    assert report.retrieval.hit_rate_at_1 >= 0.8


def test_run_harness_is_deterministic_across_repeated_calls(pipeline):
    """Same pipeline, same eval set, same TF-IDF+SVD embedder (no RNG in
    the retrieval or extractive-generation path) -> identical results on a
    second run, which matters for this harness being trustworthy as a
    regression check rather than a flaky one."""
    report_a = run_harness(pipeline)
    report_b = run_harness(pipeline)
    assert report_a.retrieval.hit_rate_at_1 == report_b.retrieval.hit_rate_at_1
    assert report_a.answers.mean_citation_precision == report_b.answers.mean_citation_precision


def test_run_harness_accepts_a_custom_eval_query_subset(pipeline):
    subset = EVAL_QUERIES[:3]
    report = run_harness(pipeline, eval_queries=subset)
    assert report.retrieval.num_queries == 3
    assert report.answers.num_queries == 3


def test_report_to_dict_is_json_serializable(pipeline):
    import json

    report = run_harness(pipeline, eval_queries=EVAL_QUERIES[:2])
    as_dict = report_to_dict(report)
    # Must not raise -- frozensets, dataclasses etc. must all have been
    # converted to plain JSON-safe types.
    serialized = json.dumps(as_dict)
    assert "retrieval" in as_dict and "answers" in as_dict
    assert len(json.loads(serialized)["retrieval"]["per_query"]) == 2
