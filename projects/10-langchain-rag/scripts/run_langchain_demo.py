#!/usr/bin/env python3
"""Milestone 21 real, runnable demonstration.

Builds this project's real LCEL-composed `rag_chain` (`src/chain.py`), runs
it against all 16 of Milestone 17's real hand-labeled eval queries, and -- to
make the "compare trade-offs vs. the hand-rolled version" requirement an
actual measurement rather than a prose opinion -- builds Milestone 19's real
`RagPipeline` side by side over the *same* corpus/embedder/generator
settings and runs the *same* 16 queries through it too, timing both and
diffing their answers query by query.

Writes `reports/langchain_rag_report.json` with the full real comparison.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M07_ROOT = PORTFOLIO_ROOT / "07-vector-db-chunks"
M09_ROOT = PORTFOLIO_ROOT / "09-rag-pipeline"

for p in (PROJECT_ROOT / "src", M07_ROOT / "data", M09_ROOT / "src"):
    sys.path.insert(0, str(p))

from chain import build_default as build_langchain_app  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from pipeline import RagPipeline  # noqa: E402

REPORT_PATH = PROJECT_ROOT / "reports" / "langchain_rag_report.json"


def run_langchain_version() -> dict:
    app = build_langchain_app()
    try:
        per_query = []
        hits = 0
        t0 = time.perf_counter()
        for eq in EVAL_QUERIES:
            result = app.ask(eq.query)
            cited_doc_ids = {c["doc_id"] for c in result["context_chunks"] if c.get("doc_id")}
            hit = bool(cited_doc_ids & eq.relevant_doc_ids)
            hits += hit
            per_query.append(
                {
                    "query": eq.query,
                    "answer": result["answer"],
                    "sources": result["sources"],
                    "grounded": result["grounded"],
                    "relevant_doc_ids": sorted(eq.relevant_doc_ids),
                    "cited_doc_ids": sorted(cited_doc_ids),
                    "hit": hit,
                }
            )
        elapsed = time.perf_counter() - t0
        return {
            "approach": "langchain_lcel",
            "grounded_in_relevant_doc_rate": hits / len(EVAL_QUERIES),
            "total_seconds": elapsed,
            "seconds_per_query": elapsed / len(EVAL_QUERIES),
            "per_query": per_query,
        }
    finally:
        app.close()


def run_handrolled_version() -> dict:
    pipeline = RagPipeline.build_default()
    try:
        per_query = []
        hits = 0
        t0 = time.perf_counter()
        for eq in EVAL_QUERIES:
            answer = pipeline.ask(eq.query)
            cited_doc_ids = {c["doc_id"] for c in answer.context_chunks if c.get("doc_id")}
            hit = bool(cited_doc_ids & eq.relevant_doc_ids)
            hits += hit
            per_query.append(
                {
                    "query": eq.query,
                    "answer": answer.answer,
                    "sources": answer.sources,
                    "grounded": answer.grounded,
                    "relevant_doc_ids": sorted(eq.relevant_doc_ids),
                    "cited_doc_ids": sorted(cited_doc_ids),
                    "hit": hit,
                }
            )
        elapsed = time.perf_counter() - t0
        return {
            "approach": "handrolled_m19",
            "grounded_in_relevant_doc_rate": hits / len(EVAL_QUERIES),
            "total_seconds": elapsed,
            "seconds_per_query": elapsed / len(EVAL_QUERIES),
            "per_query": per_query,
        }
    finally:
        pipeline.close()


def main() -> None:
    print("=== Milestone 21: LangChain-shaped (LCEL) RAG rebuild ===\n")

    print("Building and running the real LCEL chain (this project)...")
    lc_result = run_langchain_version()
    print(
        f"  grounded_in_relevant_doc_rate = {lc_result['grounded_in_relevant_doc_rate']:.4f}  "
        f"total = {lc_result['total_seconds']:.3f}s  "
        f"({lc_result['seconds_per_query']*1000:.2f} ms/query)"
    )

    print("\nBuilding and running Milestone 19's real hand-rolled RagPipeline...")
    hr_result = run_handrolled_version()
    print(
        f"  grounded_in_relevant_doc_rate = {hr_result['grounded_in_relevant_doc_rate']:.4f}  "
        f"total = {hr_result['total_seconds']:.3f}s  "
        f"({hr_result['seconds_per_query']*1000:.2f} ms/query)"
    )

    # Direct answer-text diff, query by query -- the real evidence that both
    # approaches genuinely compute the same thing, not just similar scores.
    identical_answers = 0
    diffs = []
    for lc_q, hr_q in zip(lc_result["per_query"], hr_result["per_query"], strict=True):
        if lc_q["query"] != hr_q["query"]:
            raise RuntimeError(
                "eval query ordering diverged between the two pipelines -- "
                f"{lc_q['query']!r} vs {hr_q['query']!r}"
            )
        same = lc_q["answer"] == hr_q["answer"] and lc_q["sources"] == hr_q["sources"]
        identical_answers += same
        if not same:
            diffs.append(
                {
                    "query": lc_q["query"],
                    "langchain_answer": lc_q["answer"],
                    "handrolled_answer": hr_q["answer"],
                    "langchain_sources": lc_q["sources"],
                    "handrolled_sources": hr_q["sources"],
                }
            )

    print(
        f"\nAnswer-for-answer identical on {identical_answers}/{len(EVAL_QUERIES)} queries "
        "(both approaches retrieve from the same vector store and generate with the same "
        "extractive generator -- any difference would indicate a real wiring bug in one of "
        "the two compositions, not an expected source of variation)."
    )
    if diffs:
        print(f"  {len(diffs)} quer(ies) differed -- see the report for details.")

    report = {
        "n_eval_queries": len(EVAL_QUERIES),
        "langchain_lcel": lc_result,
        "handrolled_m19": hr_result,
        "identical_answer_count": identical_answers,
        "diffs": diffs,
        "speedup_handrolled_over_langchain": (
            lc_result["total_seconds"] / hr_result["total_seconds"]
            if hr_result["total_seconds"] > 0
            else None
        ),
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2))
    print(f"\nFull report written to {REPORT_PATH.relative_to(PORTFOLIO_ROOT)}")

    if identical_answers != len(EVAL_QUERIES):
        print(
            "\nWARNING: the two approaches did not produce identical answers for every "
            "query -- investigate before trusting the comparison (see 'diffs' in the report)."
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
