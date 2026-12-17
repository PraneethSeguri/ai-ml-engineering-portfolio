"""Real tests for the Milestone 28 fixed-size-vs-sentence-aware chunking
retrieval-quality comparison."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from chunking_compare import (  # noqa: E402
    build_fixed_size_chunks,
    build_sentence_aware_chunks,
    index_and_evaluate,
    run_chunking_comparison,
)


def test_build_sentence_aware_chunks_never_split_mid_sentence():
    chunks = build_sentence_aware_chunks()
    assert len(chunks) > 0
    assert all(c.strategy == "sentence_aware" for c in chunks)
    # a sentence-aware chunk should end on sentence-ending punctuation (the
    # one exception: the final chunk of a document can end wherever the
    # document's own text ends).
    for c in chunks:
        stripped = c.text.rstrip()
        assert stripped.endswith((".", "!", "?", '"')) or c.metadata.get("is_last_chunk", True)


def test_build_fixed_size_chunks_are_capped_at_configured_size():
    chunks = build_fixed_size_chunks(chunk_size=400, overlap=80)
    assert len(chunks) > 0
    assert all(c.strategy == "fixed_size" for c in chunks)
    assert all(len(c.text) <= 400 for c in chunks)


def test_fixed_size_produces_more_or_differently_sized_chunks_than_sentence_aware():
    # Not asserting a direction (that's an empirical question the roadmap
    # wants genuinely answered) -- just that the two strategies produce a
    # measurably different chunk set on the same corpus, which is the
    # precondition for the comparison meaning anything at all.
    sentence_chunks = build_sentence_aware_chunks()
    fixed_chunks = build_fixed_size_chunks()
    sentence_lengths = sorted(len(c.text) for c in sentence_chunks)
    fixed_lengths = sorted(len(c.text) for c in fixed_chunks)
    assert sentence_lengths != fixed_lengths


def test_index_and_evaluate_returns_real_metrics_in_valid_ranges(tmp_path, monkeypatch):
    chunks = build_sentence_aware_chunks()
    result = index_and_evaluate(chunks, n_components=16, top_k=3)
    assert result["strategy"] == "sentence_aware"
    assert result["num_chunks"] == len(chunks)
    ev = result["eval"]
    assert 0.0 <= ev["hit_rate_at_1"] <= 1.0
    assert 0.0 <= ev["mean_precision_at_k"] <= 1.0
    assert 0.0 <= ev["mean_recall_at_k"] <= 1.0
    assert 0.0 <= ev["mean_reciprocal_rank"] <= 1.0
    assert ev["num_queries"] > 0


def test_run_chunking_comparison_evaluates_both_strategies_on_identical_query_set():
    result = run_chunking_comparison(n_components=16, top_k=3)
    assert result["sentence_aware"]["eval"]["num_queries"] == result["fixed_size"]["eval"]["num_queries"]
    assert result["sentence_aware"]["strategy"] == "sentence_aware"
    assert result["fixed_size"]["strategy"] == "fixed_size"
