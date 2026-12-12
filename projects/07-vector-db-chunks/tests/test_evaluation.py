import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evaluation import aggregate, evaluate_query  # noqa: E402


def test_perfect_retrieval_hit_at_1_true():
    r = evaluate_query("q", frozenset({"doc-1"}), ["doc-1", "doc-2", "doc-3"], ["c1", "c2", "c3"])
    assert r.hit_at_1 is True
    assert r.precision_at_k == pytest.approx(1 / 3)
    assert r.recall_at_k == pytest.approx(1.0)
    assert r.reciprocal_rank == pytest.approx(1.0)


def test_relevant_doc_found_at_rank_2_not_hit_at_1():
    r = evaluate_query("q", frozenset({"doc-2"}), ["doc-1", "doc-2", "doc-3"], ["c1", "c2", "c3"])
    assert r.hit_at_1 is False
    assert r.reciprocal_rank == pytest.approx(0.5)
    assert r.precision_at_k == pytest.approx(1 / 3)


def test_no_relevant_doc_retrieved_scores_zero():
    r = evaluate_query("q", frozenset({"doc-9"}), ["doc-1", "doc-2", "doc-3"], ["c1", "c2", "c3"])
    assert r.hit_at_1 is False
    assert r.precision_at_k == 0.0
    assert r.recall_at_k == 0.0
    assert r.reciprocal_rank == 0.0


def test_multiple_relevant_docs_recall_counts_distinct_relevant_docs_found():
    r = evaluate_query(
        "q", frozenset({"doc-1", "doc-5"}), ["doc-1", "doc-2", "doc-5"], ["c1", "c2", "c3"]
    )
    assert r.recall_at_k == pytest.approx(1.0)  # both relevant docs represented
    assert r.precision_at_k == pytest.approx(2 / 3)  # 2 of 3 retrieved chunks are relevant


def test_duplicate_doc_id_across_retrieved_chunks_counted_once_for_recall():
    # Same relevant doc_id contributes two chunks in the top-k -- recall
    # should not exceed 1.0 just because the same document appears twice.
    r = evaluate_query("q", frozenset({"doc-1"}), ["doc-1", "doc-1", "doc-2"], ["c1", "c2", "c3"])
    assert r.recall_at_k == pytest.approx(1.0)
    assert r.precision_at_k == pytest.approx(2 / 3)


def test_empty_retrieved_list_scores_zero_not_an_error():
    r = evaluate_query("q", frozenset({"doc-1"}), [], [])
    assert r.hit_at_1 is False
    assert r.precision_at_k == 0.0
    assert r.recall_at_k == 0.0
    assert r.reciprocal_rank == 0.0


def test_aggregate_averages_across_queries():
    r1 = evaluate_query("q1", frozenset({"d1"}), ["d1"], ["c1"])  # perfect
    r2 = evaluate_query("q2", frozenset({"d1"}), ["d2"], ["c2"])  # miss
    agg = aggregate([r1, r2])
    assert agg.num_queries == 2
    assert agg.hit_rate_at_1 == pytest.approx(0.5)
    assert agg.mean_precision_at_k == pytest.approx(0.5)
    assert agg.mean_reciprocal_rank == pytest.approx(0.5)
    assert agg.per_query == [r1, r2]


def test_aggregate_rejects_empty_results_list():
    with pytest.raises(ValueError):
        aggregate([])
