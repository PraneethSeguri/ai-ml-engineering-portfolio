"""Milestone 28 report script: runs the real head-to-head store benchmark
and the real chunking-strategy comparison, prints a human-readable summary,
and writes `reports/deep_dive_results.json` with every real figure (not
estimates) — same pattern every prior milestone's demo script established.

Run from this project's root:
    python3 scripts/run_deep_dive.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from bench_harness import run_full_benchmark  # noqa: E402
from chunking_compare import run_chunking_comparison  # noqa: E402


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def main() -> dict:
    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)

    print("=== Milestone 28: Vector DB deep dive ===\n")
    print("--- Part 1: VectorIndex (FAISS-shaped) vs ChromaLikeClient (Chroma-shaped) ---")
    bench = run_full_benchmark(repeats=20, reports_dir=reports_dir)

    vi = bench["vector_index"]
    ch = bench["chroma_store"]
    print(f"Corpus: {bench['num_chunks']} chunks, dim={bench['embedding_dim']}, "
          f"{bench['num_eval_queries']} eval queries, top_k={bench['top_k']}\n")
    print(f"{'metric':<32}{'VectorIndex':<22}{'ChromaLikeClient':<22}")
    print(f"{'indexing time (s)':<32}{vi['index_time_seconds']:<22.6f}{ch['index_time_seconds']:<22.6f}")
    print(f"{'query time mean (s)':<32}{vi['query_time_seconds_mean']:<22.6f}{ch['query_time_seconds_mean']:<22.6f}")
    print(f"{'query time stdev (s)':<32}{vi['query_time_seconds_stdev']:<22.6f}{ch['query_time_seconds_stdev']:<22.6f}")
    print(f"{'peak mem during index':<32}{_fmt_bytes(vi['peak_memory_bytes_during_index']):<22}{_fmt_bytes(ch['peak_memory_bytes_during_index']):<22}")
    print(f"{'on-disk footprint':<32}{_fmt_bytes(vi['on_disk_bytes']):<22}{_fmt_bytes(ch['on_disk_bytes']):<22}")
    print(f"{'hit_rate@1':<32}{vi['eval']['hit_rate_at_1']:<22.4f}{ch['eval']['hit_rate_at_1']:<22.4f}")
    print(f"{'mean precision@k':<32}{vi['eval']['mean_precision_at_k']:<22.4f}{ch['eval']['mean_precision_at_k']:<22.4f}")
    print(f"{'mean recall@k':<32}{vi['eval']['mean_recall_at_k']:<22.4f}{ch['eval']['mean_recall_at_k']:<22.4f}")
    print(f"{'mean reciprocal rank':<32}{vi['eval']['mean_reciprocal_rank']:<22.4f}{ch['eval']['mean_reciprocal_rank']:<22.4f}")

    print("\n--- Part 2: sentence-aware vs fixed-size chunking retrieval quality ---")
    chunking = run_chunking_comparison(n_components=16, top_k=3)
    sa = chunking["sentence_aware"]
    fs = chunking["fixed_size"]
    print(f"{'metric':<32}{'sentence_aware':<22}{'fixed_size':<22}")
    print(f"{'num chunks':<32}{sa['num_chunks']:<22}{fs['num_chunks']:<22}")
    print(f"{'mean chunk chars':<32}{sa['mean_chunk_chars']:<22.1f}{fs['mean_chunk_chars']:<22.1f}")
    print(f"{'hit_rate@1':<32}{sa['eval']['hit_rate_at_1']:<22.4f}{fs['eval']['hit_rate_at_1']:<22.4f}")
    print(f"{'mean precision@k':<32}{sa['eval']['mean_precision_at_k']:<22.4f}{fs['eval']['mean_precision_at_k']:<22.4f}")
    print(f"{'mean recall@k':<32}{sa['eval']['mean_recall_at_k']:<22.4f}{fs['eval']['mean_recall_at_k']:<22.4f}")
    print(f"{'mean reciprocal rank':<32}{sa['eval']['mean_reciprocal_rank']:<22.4f}{fs['eval']['mean_reciprocal_rank']:<22.4f}")

    full_report = {"store_benchmark": bench, "chunking_comparison": chunking}
    out_path = reports_dir / "deep_dive_results.json"
    with open(out_path, "w") as f:
        json.dump(full_report, f, indent=2)
    print(f"\nWrote {out_path}")
    return full_report


if __name__ == "__main__":
    main()
