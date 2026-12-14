#!/usr/bin/env python3
"""Milestone 22 real, runnable demonstration: builds the real `RagPipeline`
(Milestone 19, fresh in-memory), runs all 4 prompt variants against all 16
of Milestone 17's real hand-labeled eval questions through the real
retrieve-then-generate-then-format-then-parse-then-validate chain, prints a
per-variant summary table, and writes every real number to
`reports/prompt_variant_report.json`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from contract_tester import run_contract_tests  # noqa: E402
from pipeline_access import EVAL_QUERIES, RagPipeline  # noqa: E402
from prompts import PROMPT_VARIANTS  # noqa: E402

REPORTS_DIR = PROJECT_ROOT / "reports"


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    print("Building full RAG pipeline (in-memory index) ...")
    pipeline = RagPipeline.build_default()
    try:
        questions = [eq.query for eq in EVAL_QUERIES]
        print(
            f"Running {len(PROMPT_VARIANTS)} prompt variants x "
            f"{len(questions)} real hand-labeled eval queries "
            f"({len(PROMPT_VARIANTS) * len(questions)} total cases) ...\n"
        )

        results = run_contract_tests(pipeline, questions, PROMPT_VARIANTS)

        header = f"{'variant':<24}{'parse_rate':>12}{'schema_valid_rate':>20}{'strategies':>14}"
        print(header)
        print("-" * len(header))
        for variant in PROMPT_VARIANTS:
            r = results[variant.name]
            strategies = ",".join(r.to_report_dict()["strategies_used"]) or "-"
            print(
                f"{variant.name:<24}{r.parse_rate:>12.4f}{r.schema_valid_rate:>20.4f}{strategies:>14}"
            )

        report = {
            "num_questions": len(questions),
            "variants": [results[v.name].to_report_dict() for v in PROMPT_VARIANTS],
        }
        report_path = REPORTS_DIR / "prompt_variant_report.json"
        report_path.write_text(json.dumps(report, indent=2))
        print(f"\nWrote {report_path.relative_to(PROJECT_ROOT)}")
    finally:
        pipeline.close()


if __name__ == "__main__":
    main()
