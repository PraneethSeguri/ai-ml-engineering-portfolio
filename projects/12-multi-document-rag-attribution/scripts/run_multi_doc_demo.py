#!/usr/bin/env python3
"""Real, runnable demonstration of Milestone 23: builds the real pipeline,
runs it against this project's own cross-document eval set plus all 16 of
Milestone 17's single-document eval queries, prints a per-query attribution
breakdown, and writes `reports/multi_doc_attribution_report.json` with the
honest, measured results (not hand-written numbers).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from multi_doc_pipeline import MultiDocRagPipeline  # noqa: E402
from pipeline_access import EVAL_QUERIES, MULTI_DOC_EVAL_QUERIES  # noqa: E402

REPORT_PATH = Path(__file__).resolve().parents[1] / "reports" / "multi_doc_attribution_report.json"


def main() -> None:
    pipeline = MultiDocRagPipeline.build_default()
    try:
        print("=" * 88)
        print("Milestone 23 -- cross-document eval queries (hand-labeled as spanning 2 docs)")
        print("=" * 88)
        multi_doc_results = []
        for eval_query in MULTI_DOC_EVAL_QUERIES:
            answer = pipeline.ask(eval_query.query)
            attributed_doc_ids = [a.doc_id for a in answer.attributions]
            print(f"\nQ: {eval_query.query}")
            print(f"   expected docs:   {sorted(eval_query.relevant_doc_ids)}")
            print(f"   attributed docs: {attributed_doc_ids}")
            print(f"   is_multi_document: {answer.is_multi_document}")
            for a in answer.attributions:
                print(
                    f"     - [{a.doc_id}] {a.title} "
                    f"(top_relevance={a.top_relevance:.4f}, "
                    f"{a.sentence_count} sentence(s))"
                )
            multi_doc_results.append(
                {
                    "query": eval_query.query,
                    "expected_doc_ids": sorted(eval_query.relevant_doc_ids),
                    "attributed_doc_ids": attributed_doc_ids,
                    "is_multi_document": answer.is_multi_document,
                    "document_count": answer.document_count,
                    "grounded": answer.grounded,
                }
            )

        print("\n" + "=" * 88)
        print("Milestone 17's full 16-query eval set run through this project's pipeline")
        print("=" * 88)
        full_set_results = []
        multi_doc_count = 0
        for eval_query in EVAL_QUERIES:
            answer = pipeline.ask(eval_query.query)
            if answer.is_multi_document:
                multi_doc_count += 1
            full_set_results.append(
                {
                    "query": eval_query.query,
                    "labeled_relevant_doc_ids": sorted(eval_query.relevant_doc_ids),
                    "attributed_doc_ids": [a.doc_id for a in answer.attributions],
                    "is_multi_document": answer.is_multi_document,
                    "grounded": answer.grounded,
                }
            )
        print(
            f"\n{multi_doc_count}/{len(EVAL_QUERIES)} of Milestone 17's eval queries "
            f"came back multi-document at n_results={pipeline._n_results} "  # noqa: SLF001
            f"(these were hand-labeled single-document or cross-cutting "
            f"independently of this project)."
        )

        report = {
            "multi_doc_eval_set_results": multi_doc_results,
            "full_eval_set_results": full_set_results,
            "full_eval_set_multi_document_count": multi_doc_count,
            "full_eval_set_total": len(EVAL_QUERIES),
        }
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, indent=2))
        print(f"\nWrote {REPORT_PATH.relative_to(Path.cwd()) if REPORT_PATH.is_relative_to(Path.cwd()) else REPORT_PATH}")
    finally:
        pipeline.close()


if __name__ == "__main__":
    main()
