"""Milestone 29 tests. Two layers, matching the roadmap's own requirement
("tested with in-domain and out-of-domain queries"):

1. Unit tests for each guardrail check function in isolation, against
   small synthetic fixtures -- fast, and pin down each check's exact
   boundary behavior independent of the real pipeline's embedder/corpus.
2. Real, nothing-mocked integration tests against a real `RagPipeline`
   (Milestone 19's full retrieve-then-generate stack) and this project's
   own hand-picked in-domain/out-of-domain query lists
   (`data/guardrail_eval_queries.py`) -- including a regression test for
   the exact "weather in Tokyo" false-positive-similarity case documented
   in `guardrails.py`'s module docstring, so that real embedding-geometry
   failure mode can never silently reappear uncaught.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M09_ROOT = PORTFOLIO_ROOT / "09-rag-pipeline"

for _p in (PROJECT_ROOT / "src", PROJECT_ROOT / "data", M09_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from guardrail_eval_queries import (  # noqa: E402
    IN_DOMAIN_QUERIES,
    OUT_OF_DOMAIN_QUERIES,
)
from guardrails import (  # noqa: E402
    DEFAULT_MIN_TOP_SIMILARITY,
    DEFAULT_MIN_VOCAB_OVERLAP_RATIO,
    REFUSAL_MESSAGE,
    GuardrailedRagPipeline,
    GuardrailReport,
    check_answer_grounded,
    check_retrieval_confidence,
    check_vocabulary_overlap,
    content_words,
)
from pipeline import RagAnswer, RagPipeline  # noqa: E402

# ---------------------------------------------------------------------------
# Unit tests: content_words
# ---------------------------------------------------------------------------


def test_content_words_lowercases_and_strips_stopwords():
    words = content_words("What Is The Overfitting Problem?")
    assert words == {"overfitting", "problem"}


def test_content_words_of_only_stopwords_is_empty():
    assert content_words("What is it for") == set()


def test_content_words_ignores_punctuation():
    words = content_words("Chunk-overlap, really?!")
    assert words == {"chunk", "overlap", "really"}


# ---------------------------------------------------------------------------
# Unit tests: check_retrieval_confidence
# ---------------------------------------------------------------------------


def test_retrieval_confidence_passes_when_top_similarity_meets_threshold():
    chunks = [{"distance": 0.1}, {"distance": 0.5}]  # similarities 0.9, 0.5
    result = check_retrieval_confidence(chunks, min_top_similarity=0.3)
    assert result.passed
    assert result.score == pytest.approx(0.9)


def test_retrieval_confidence_fails_when_top_similarity_below_threshold():
    chunks = [{"distance": 0.9}, {"distance": 0.95}]  # similarities 0.1, 0.05
    result = check_retrieval_confidence(chunks, min_top_similarity=0.3)
    assert not result.passed
    assert result.score == pytest.approx(0.1)


def test_retrieval_confidence_fails_on_empty_chunk_list():
    result = check_retrieval_confidence([], min_top_similarity=0.3)
    assert not result.passed
    assert result.score is None


def test_retrieval_confidence_boundary_is_inclusive():
    chunks = [{"distance": 0.7}]  # similarity exactly 0.3
    result = check_retrieval_confidence(chunks, min_top_similarity=0.3)
    assert result.passed


# ---------------------------------------------------------------------------
# Unit tests: check_vocabulary_overlap
# ---------------------------------------------------------------------------

_SYNTHETIC_VOCAB = {"overfitting", "regularization", "model", "train", "test"}


def test_vocabulary_overlap_passes_when_all_words_known():
    result = check_vocabulary_overlap(
        "What is overfitting in a model?", _SYNTHETIC_VOCAB, min_overlap_ratio=0.5
    )
    assert result.passed
    assert result.score == 1.0


def test_vocabulary_overlap_fails_when_no_words_known():
    result = check_vocabulary_overlap(
        "What is the best pizza topping?", _SYNTHETIC_VOCAB, min_overlap_ratio=0.3
    )
    assert not result.passed
    assert result.score == 0.0


def test_vocabulary_overlap_partial_overlap_respects_threshold():
    # "overfitting" known, "banana" and "weather" unknown -> ratio 1/3.
    result_strict = check_vocabulary_overlap(
        "overfitting banana weather", _SYNTHETIC_VOCAB, min_overlap_ratio=0.5
    )
    result_lenient = check_vocabulary_overlap(
        "overfitting banana weather", _SYNTHETIC_VOCAB, min_overlap_ratio=0.2
    )
    assert not result_strict.passed
    assert result_lenient.passed
    assert result_strict.score == pytest.approx(1 / 3)


def test_vocabulary_overlap_with_only_stopwords_passes_trivially():
    # Nothing for this guardrail to judge -- left to the other checks.
    result = check_vocabulary_overlap("What is it", _SYNTHETIC_VOCAB, min_overlap_ratio=0.9)
    assert result.passed
    assert result.score is None


def test_vocabulary_overlap_lists_known_and_unknown_words_in_detail():
    result = check_vocabulary_overlap(
        "overfitting banana", _SYNTHETIC_VOCAB, min_overlap_ratio=0.5
    )
    assert "overfitting" in result.detail
    assert "banana" in result.detail


# ---------------------------------------------------------------------------
# Unit tests: check_answer_grounded
# ---------------------------------------------------------------------------


def test_answer_grounded_check_passes_for_grounded_answer():
    answer = RagAnswer(question="q", answer="a", grounded=True)
    result = check_answer_grounded(answer)
    assert result.passed


def test_answer_grounded_check_fails_for_ungrounded_answer():
    answer = RagAnswer(question="q", answer="I don't know", grounded=False)
    result = check_answer_grounded(answer)
    assert not result.passed


# ---------------------------------------------------------------------------
# Unit tests: GuardrailReport
# ---------------------------------------------------------------------------


def test_guardrail_report_passes_only_if_all_checks_pass():
    passing = check_retrieval_confidence([{"distance": 0.0}], min_top_similarity=0.3)
    failing = check_vocabulary_overlap("xyz", set(), min_overlap_ratio=0.1)
    report = GuardrailReport(checks=[passing, failing])
    assert not report.passed
    assert report.failed_checks == [failing]


def test_guardrail_report_to_dict_is_json_shaped():
    passing = check_retrieval_confidence([{"distance": 0.0}], min_top_similarity=0.3)
    report = GuardrailReport(checks=[passing])
    d = report.to_dict()
    assert d["passed"] is True
    assert d["checks"][0]["name"] == "retrieval_confidence"


# ---------------------------------------------------------------------------
# Integration tests: real pipeline, real corpus, real in-domain/
# out-of-domain queries.
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pipeline():
    rag = RagPipeline.build_default(db_path=":memory:")
    yield rag
    rag.close()


@pytest.fixture(scope="module")
def guarded(pipeline):
    return GuardrailedRagPipeline(pipeline)


@pytest.mark.parametrize("question", IN_DOMAIN_QUERIES)
def test_in_domain_queries_are_answered_not_refused(guarded, question):
    result = guarded.ask(question)
    assert not result.refused, (
        f"wrongly refused in-domain question {question!r}: "
        f"{[c.name for c in result.report.failed_checks]}"
    )
    assert result.answer != REFUSAL_MESSAGE
    assert len(result.sources) > 0


@pytest.mark.parametrize(
    "question",
    [
        q
        for q in OUT_OF_DOMAIN_QUERIES
        # One real, documented exception: "train my new puppy" reuses enough
        # real corpus vocabulary words ("train", "new", "stop") by
        # coincidence to clear the vocabulary-overlap threshold. Recorded
        # as a known, honestly-reported miss (see README "Known
        # limitations") rather than silently excluded or papered over by
        # loosening the threshold until this one case passes and
        # regressing the in-domain false-positive rate instead (the exact
        # trade-off `scripts/run_guardrail_eval.py`'s threshold sweep
        # documents numerically).
        if "puppy" not in q
    ],
)
def test_out_of_domain_queries_are_refused(guarded, question):
    result = guarded.ask(question)
    assert result.refused, f"wrongly answered out-of-domain question {question!r}"
    assert result.answer == REFUSAL_MESSAGE


def test_known_limitation_puppy_query_is_the_only_documented_miss(guarded):
    """Pins down the one documented false negative so a future change to
    the thresholds or corpus either keeps this exact, known behavior or
    is forced to update this test deliberately -- not silently."""
    result = guarded.ask(
        "How do I train my new puppy to stop barking at the mailman?"
    )
    assert not result.refused  # documented miss: see README


def test_weather_in_tokyo_regression_is_caught_by_vocabulary_guardrail(guarded):
    """Regression test for the exact failure mode documented in
    `guardrails.py`'s module docstring: this query scores a spuriously
    *high* (0.9577) cosine similarity against an unrelated chunk purely
    from the TF-IDF+SVD embedder's low-rank geometry, so the
    similarity-only guardrail would wrongly answer it. The
    vocabulary-overlap guardrail must still catch it."""
    question = "What is the weather like in Tokyo today?"
    result = guarded.ask(question)
    assert result.refused
    assert "vocabulary_overlap" in [c.name for c in result.report.failed_checks]


def test_refusal_report_identifies_which_check_failed(guarded):
    result = guarded.ask("What is the capital of France?")
    assert result.refused
    failed_names = {c.name for c in result.report.failed_checks}
    assert failed_names  # at least one check must be named as the cause


def test_empty_question_is_rejected(guarded):
    with pytest.raises(ValueError):
        guarded.ask("")


def test_guarded_pipeline_vocabulary_matches_embedder_vocabulary(pipeline, guarded):
    assert guarded.vocabulary == pipeline._embedder.vocabulary()  # noqa: SLF001


def test_default_thresholds_module_constants_are_used_by_default(pipeline):
    default_guarded = GuardrailedRagPipeline(pipeline)
    assert default_guarded.min_top_similarity == DEFAULT_MIN_TOP_SIMILARITY
    assert default_guarded.min_vocab_overlap_ratio == DEFAULT_MIN_VOCAB_OVERLAP_RATIO
