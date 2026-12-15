"""Milestone 24 real demo: run Milestone 17's 16 hand-labeled eval
questions through the real Milestone 19 RAG pipeline twice -- once cold
(nothing cached yet) and once warm (every question repeated) -- and
measure the *real* wall-clock time and *real* underlying-call counts for
both passes. Also warms and re-queries Milestone 8's embedder directly to
show the embedding-level cache (as opposed to the query/answer-level
cache) doing real work on repeated sentences (every corpus chunk's text is
re-embedded as part of building a second pipeline instance, standing in
for "the same chunks get re-indexed after a service restart").

Writes `reports/caching_report.json` with every number below, and prints a
human-readable summary to stdout.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _THIS_DIR.parent
sys.path.insert(0, str(_PROJECT_ROOT / "src"))

from cached_embedder import CachingEmbedder  # noqa: E402
from cached_pipeline import CachingRagPipeline  # noqa: E402
from pipeline_access import EVAL_QUERIES, RagPipeline, SentenceEmbedder  # noqa: E402
from sqlite_cache import SqliteCache  # noqa: E402


def run_query_cache_demo(cache_db_path: str) -> dict:
    with RagPipeline.build_default() as real_pipeline:
        cache = SqliteCache(cache_db_path)
        caching = CachingRagPipeline(real_pipeline, cache)

        questions = [q.query for q in EVAL_QUERIES]

        cold_start = time.perf_counter()
        for question in questions:
            caching.ask(question)
        cold_elapsed = time.perf_counter() - cold_start
        real_calls_after_cold_pass = caching.real_ask_calls

        warm_start = time.perf_counter()
        for question in questions:
            caching.ask(question)  # every one of these is a cache hit
        warm_elapsed = time.perf_counter() - warm_start
        real_calls_after_warm_pass = caching.real_ask_calls

        cache.close()

        return {
            "n_questions": len(questions),
            "cold_pass_seconds": round(cold_elapsed, 6),
            "warm_pass_seconds": round(warm_elapsed, 6),
            "speedup_factor": (
                round(cold_elapsed / warm_elapsed, 2) if warm_elapsed > 0 else None
            ),
            "real_ask_calls_after_cold_pass": real_calls_after_cold_pass,
            "real_ask_calls_after_warm_pass": real_calls_after_warm_pass,
            "real_ask_calls_added_by_warm_pass": (
                real_calls_after_warm_pass - real_calls_after_cold_pass
            ),
            "cache_stats": caching.cache_stats(),
        }


def run_embedding_cache_demo() -> dict:
    corpus = [q.query for q in EVAL_QUERIES]
    embedder = SentenceEmbedder(n_components=8, random_state=42).fit(corpus)

    cache = SqliteCache(":memory:")
    caching = CachingEmbedder(embedder, cache)

    cold_start = time.perf_counter()
    caching.encode(corpus)  # every sentence is a real miss
    cold_elapsed = time.perf_counter() - cold_start
    calls_after_cold = caching.real_encode_calls

    warm_start = time.perf_counter()
    caching.encode(corpus)  # every sentence is a real hit
    warm_elapsed = time.perf_counter() - warm_start
    calls_after_warm = caching.real_encode_calls

    # Half-new batch: half of these sentences were already embedded above,
    # half are brand new -- proves partial-hit batches only pay for the
    # genuinely new sentences.
    half_new_batch = corpus[: len(corpus) // 2] + [
        "A brand new sentence never embedded before in this run.",
        "Another genuinely new sentence to force a partial-hit batch.",
    ]
    mixed_start = time.perf_counter()
    caching.encode(half_new_batch)
    mixed_elapsed = time.perf_counter() - mixed_start
    calls_after_mixed = caching.real_encode_calls
    sentences_after_mixed = caching.real_sentences_encoded

    return {
        "n_sentences": len(corpus),
        "cold_pass_seconds": round(cold_elapsed, 6),
        "warm_pass_seconds": round(warm_elapsed, 6),
        "speedup_factor": round(cold_elapsed / warm_elapsed, 2) if warm_elapsed > 0 else None,
        "real_encode_calls_after_cold_pass": calls_after_cold,
        "real_encode_calls_after_warm_pass": calls_after_warm,
        "mixed_batch_seconds": round(mixed_elapsed, 6),
        "real_encode_calls_after_mixed_batch": calls_after_mixed,
        "real_sentences_encoded_total": sentences_after_mixed,
        "cache_stats": caching.cache_stats(),
    }


def run_persistence_demo(cache_db_path: str) -> dict:
    """Proves the query cache built in `run_query_cache_demo` really is on
    disk: open a brand-new `SqliteCache`/`CachingRagPipeline` pair against
    the *same* file and a *fresh* real pipeline, and show the first
    question from that run is still a hit with zero new real `.ask()`
    calls -- the "survives a restart" property this milestone asks for."""
    with RagPipeline.build_default() as fresh_pipeline:
        cache = SqliteCache(cache_db_path)
        rows_before = cache.count()
        caching = CachingRagPipeline(fresh_pipeline, cache)
        question = EVAL_QUERIES[0].query
        caching.ask(question)
        result = {
            "question": question,
            "real_ask_calls_against_fresh_process": caching.real_ask_calls,
            "rows_found_on_disk_before_this_call": rows_before,
        }
        cache.close()
        return result


def main() -> None:
    reports_dir = _PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    cache_db_path = str(reports_dir / "query_cache_demo.sqlite3")
    # Start from a clean file each run so the report reflects *this* run's
    # real cold/warm numbers, not whatever was left over from a prior run.
    Path(cache_db_path).unlink(missing_ok=True)

    print("=== Milestone 24: Caching Layer Demo ===\n")

    print("--- Query/answer cache (CachingRagPipeline) ---")
    query_results = run_query_cache_demo(cache_db_path)
    print(json.dumps(query_results, indent=2))

    print("\n--- Persistence across a fresh pipeline + cache instance ---")
    persistence_results = run_persistence_demo(cache_db_path)
    print(json.dumps(persistence_results, indent=2))

    print("\n--- Embedding cache (CachingEmbedder) ---")
    embedding_results = run_embedding_cache_demo()
    print(json.dumps(embedding_results, indent=2))

    report = {
        "milestone": 24,
        "title": "Caching layer for repeated queries/embeddings",
        "query_cache_demo": query_results,
        "persistence_demo": persistence_results,
        "embedding_cache_demo": embedding_results,
    }
    report_path = reports_dir / "caching_report.json"
    report_path.write_text(json.dumps(report, indent=2))
    print(f"\nFull report written to {report_path}")


if __name__ == "__main__":
    main()
