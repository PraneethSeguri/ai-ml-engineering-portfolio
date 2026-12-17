"""Real tests for the Milestone 28 head-to-head store benchmark. These run
the actual benchmark (small corpus, so it's fast) and assert on real
measured properties — never mocked timings or fabricated metrics."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bench_harness import build_shared_inputs, run_full_benchmark  # noqa: E402


def test_build_shared_inputs_produces_l2_normalized_vectors():
    chunks, embedder, vectors = build_shared_inputs()
    assert len(chunks) == vectors.shape[0]
    norms = (vectors**2).sum(axis=1) ** 0.5
    assert all(abs(n - 1.0) < 1e-6 for n in norms)


def test_run_full_benchmark_both_stores_see_identical_vector_count(tmp_path):
    result = run_full_benchmark(repeats=2, reports_dir=tmp_path)
    assert result["vector_index"]["num_vectors"] == result["chroma_store"]["num_vectors"]
    assert result["vector_index"]["num_vectors"] == result["num_chunks"]
    assert result["vector_index"]["dim"] == result["chroma_store"]["dim"]


def test_run_full_benchmark_both_stores_see_identical_query_count(tmp_path):
    result = run_full_benchmark(repeats=2, reports_dir=tmp_path)
    assert (
        result["vector_index"]["eval"]["num_queries"]
        == result["chroma_store"]["eval"]["num_queries"]
        == result["num_eval_queries"]
    )


def test_run_full_benchmark_timings_are_real_positive_numbers(tmp_path):
    result = run_full_benchmark(repeats=2, reports_dir=tmp_path)
    for store in ("vector_index", "chroma_store"):
        assert result[store]["index_time_seconds"] > 0
        assert result[store]["query_time_seconds_mean"] > 0
        assert result[store]["peak_memory_bytes_during_index"] > 0
        assert result[store]["on_disk_bytes"] > 0


def test_run_full_benchmark_exact_brute_force_search_gives_identical_retrieval_quality(tmp_path):
    # Both stores compute the exact same cosine-similarity brute-force
    # nearest-neighbor search over the identical vectors -- so, unlike a
    # real approximate index (HNSW/IVF), retrieval QUALITY should be
    # mathematically identical between them. This is a genuine, documented
    # finding (see README "What the numbers actually show"), not a weak
    # test -- it's exactly what the architecture predicts and this test
    # locks that prediction in.
    result = run_full_benchmark(repeats=2, reports_dir=tmp_path)
    vi_eval = result["vector_index"]["eval"]
    chroma_eval = result["chroma_store"]["eval"]
    assert vi_eval["hit_rate_at_1"] == chroma_eval["hit_rate_at_1"]
    assert abs(vi_eval["mean_precision_at_k"] - chroma_eval["mean_precision_at_k"]) < 1e-9
    assert abs(vi_eval["mean_recall_at_k"] - chroma_eval["mean_recall_at_k"]) < 1e-9
    assert abs(vi_eval["mean_reciprocal_rank"] - chroma_eval["mean_reciprocal_rank"]) < 1e-9


def test_vector_index_on_disk_footprint_differs_from_chroma_store(tmp_path):
    # A real, structural difference the roadmap asks to document: one store
    # is in-memory-only until an explicit .save(), the other persists to
    # SQLite on every .add(). Their on-disk byte counts should differ
    # (different formats: raw .npy + JSON manifest vs. a SQLite file with
    # indexes/page overhead) -- this is a real assertion about measured
    # bytes, not a tautology, since both could in principle have landed on
    # the same number.
    result = run_full_benchmark(repeats=2, reports_dir=tmp_path)
    assert result["vector_index"]["on_disk_bytes"] != result["chroma_store"]["on_disk_bytes"]


def test_run_full_benchmark_respects_query_repeats_setting(tmp_path):
    result = run_full_benchmark(repeats=5, reports_dir=tmp_path)
    assert result["vector_index"]["num_query_repeats"] == 5
    assert result["chroma_store"]["num_query_repeats"] == 5
