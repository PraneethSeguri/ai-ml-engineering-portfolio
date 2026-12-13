#!/usr/bin/env python3
"""Milestone 20 real, runnable demonstration of the RAG evaluation harness.

1. Builds the full `RagPipeline` (same `build_default()` cold-start path
   Milestone 19's own demo script uses, fresh in-memory each run).
2. Runs `rag_eval_harness.run_harness()` -- Milestone 17's retrieval metrics
   plus this milestone's new answer-grounding/citation metrics -- against
   all 16 of Milestone 17's real hand-labeled eval queries.
3. Prints a human-readable summary table and writes every real number to
   `reports/rag_evaluation_report.json`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from pipeline import RagPipeline  # noqa: E402
from rag_eval_harness import EVAL_QUERIES, report_to_dict, run_harness  # noqa: E402

REPORTS_DIR = PROJECT_ROOT / "reports"


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Building full RAG pipeline (in-memory index) ...")
    rag = RagPipeline.build_default(db_path=":memory:")
    print(f"Pipeline ready: {rag.is_ready}")

    print(
        f"\nRunning the Milestone 20 evaluation harness against all "
        f"{len(EVAL_QUERIES)} real hand-labeled eval queries ..."
    )
    report = run_harness(rag)
    rag.close()

    r = report.retrieval
    a = report.answers
    print("\n=== Retrieval quality (Milestone 17's metrics, reused) ===")
    print(f"  hit_rate@1          = {r.hit_rate_at_1:.4f}")
    print(f"  mean precision@k    = {r.mean_precision_at_k:.4f}")
    print(f"  mean recall@k       = {r.mean_recall_at_k:.4f}")
    print(f"  mean reciprocal rank = {r.mean_reciprocal_rank:.4f}")

    print("\n=== Answer-grounding / citation quality (new, Milestone 20) ===")
    print(f"  mean citation precision = {a.mean_citation_precision:.4f}")
    print(f"  mean citation recall    = {a.mean_citation_recall:.4f}")
    print(f"  citation hit rate       = {a.citation_hit_rate:.4f}")
    print(f"  grounded rate           = {a.grounded_rate:.4f}")
    print(f"  non-empty answer rate   = {a.non_empty_answer_rate:.4f}")

    print("\nPer-query citation precision/recall:")
    for pr in a.per_query:
        print(
            f"  P={pr.citation_precision:.2f} R={pr.citation_recall:.2f} "
            f"grounded={pr.fully_grounded!s:<5} :: {pr.query}"
        )

    report_dict = {
        "milestone": 20,
        "description": (
            "RAG evaluation harness: retrieval precision/recall/MRR (reusing "
            "Milestone 17's metrics unchanged) plus new answer-grounding and "
            "citation-overlap checks against Milestone 17's 16 hand-labeled "
            "query/relevant-doc_id pairs."
        ),
        **report_to_dict(report),
    }
    report_path = REPORTS_DIR / "rag_evaluation_report.json"
    report_path.write_text(json.dumps(report_dict, indent=2))
    print(f"\nWrote {report_path.relative_to(PROJECT_ROOT)}")


if __name__ == "__main__":
    main()
