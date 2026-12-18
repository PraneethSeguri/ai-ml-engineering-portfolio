"""Real guardrail evaluation: runs every in-domain and out-of-domain query
in `data/eval_queries.py` through `GuardrailedRagPipeline.ask()`, treats
"should the pipeline have answered" as the ground-truth label (in-domain
-> should answer, out-of-domain -> should refuse), and reports a real
confusion matrix plus precision/recall/F1 for the "refuse" decision --
both at the module's default thresholds and across a small threshold
sweep, so the defaults in `guardrails.py` are an empirical choice, not a
guess. Writes `reports/guardrail_eval_report.json`.

Run from this project's root:
    python3 scripts/run_guardrail_eval.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"

for _p in (_THIS_PROJECT_ROOT / "src", _THIS_PROJECT_ROOT / "data", _M09_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from guardrail_eval_queries import IN_DOMAIN_QUERIES, OUT_OF_DOMAIN_QUERIES  # noqa: E402
from guardrails import (  # noqa: E402
    DEFAULT_MIN_TOP_SIMILARITY,
    DEFAULT_MIN_VOCAB_OVERLAP_RATIO,
    GuardrailedRagPipeline,
)
from pipeline import RagPipeline  # noqa: E402


def evaluate_at_thresholds(
    pipeline: RagPipeline,
    min_top_similarity: float,
    min_vocab_overlap_ratio: float,
) -> dict:
    guarded = GuardrailedRagPipeline(
        pipeline,
        min_top_similarity=min_top_similarity,
        min_vocab_overlap_ratio=min_vocab_overlap_ratio,
    )

    results = []
    true_positive = 0  # out-of-domain, correctly refused
    false_negative = 0  # out-of-domain, wrongly answered (the dangerous case)
    true_negative = 0  # in-domain, correctly answered
    false_positive = 0  # in-domain, wrongly refused

    for query in IN_DOMAIN_QUERIES:
        answer = guarded.ask(query)
        results.append(
            {
                "query": query,
                "label": "in_domain",
                "refused": answer.refused,
                "failed_checks": [c.name for c in answer.report.failed_checks],
            }
        )
        if answer.refused:
            false_positive += 1
        else:
            true_negative += 1

    for query in OUT_OF_DOMAIN_QUERIES:
        answer = guarded.ask(query)
        results.append(
            {
                "query": query,
                "label": "out_of_domain",
                "refused": answer.refused,
                "failed_checks": [c.name for c in answer.report.failed_checks],
            }
        )
        if answer.refused:
            true_positive += 1
        else:
            false_negative += 1

    precision = (
        true_positive / (true_positive + false_positive)
        if (true_positive + false_positive) > 0
        else float("nan")
    )
    recall = (
        true_positive / (true_positive + false_negative)
        if (true_positive + false_negative) > 0
        else float("nan")
    )
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else float("nan")
    )

    return {
        "min_top_similarity": min_top_similarity,
        "min_vocab_overlap_ratio": min_vocab_overlap_ratio,
        "confusion_matrix": {
            "true_positive_refused_ood": true_positive,
            "false_negative_answered_ood": false_negative,
            "true_negative_answered_in_domain": true_negative,
            "false_positive_refused_in_domain": false_positive,
        },
        "refuse_precision": precision,
        "refuse_recall": recall,
        "refuse_f1": f1,
        "n_in_domain": len(IN_DOMAIN_QUERIES),
        "n_out_of_domain": len(OUT_OF_DOMAIN_QUERIES),
        "per_query_results": results,
    }


def main() -> None:
    pipeline = RagPipeline.build_default()
    try:
        default_result = evaluate_at_thresholds(
            pipeline, DEFAULT_MIN_TOP_SIMILARITY, DEFAULT_MIN_VOCAB_OVERLAP_RATIO
        )

        # Small, honest threshold sweep: shows the default wasn't cherry-picked
        # and documents the real precision/recall trade-off at other settings.
        sweep = []
        for sim in (0.0, 0.15, 0.30, 0.45, 0.60):
            for vocab_ratio in (0.0, 0.2, 0.25, 0.30, 0.33, 0.35, 0.4, 0.6):
                r = evaluate_at_thresholds(pipeline, sim, vocab_ratio)
                sweep.append(
                    {
                        "min_top_similarity": sim,
                        "min_vocab_overlap_ratio": vocab_ratio,
                        "confusion_matrix": r["confusion_matrix"],
                        "refuse_precision": r["refuse_precision"],
                        "refuse_recall": r["refuse_recall"],
                        "refuse_f1": r["refuse_f1"],
                    }
                )

        # Also isolate each guardrail's individual contribution: similarity
        # check alone (vocab ratio forced to 0.0, i.e. disabled) vs. vocab
        # check alone (similarity forced to 0.0, i.e. disabled), at the
        # chosen default's "on" threshold for whichever one is active.
        similarity_only = evaluate_at_thresholds(
            pipeline, DEFAULT_MIN_TOP_SIMILARITY, 0.0
        )
        vocabulary_only = evaluate_at_thresholds(
            pipeline, 0.0, DEFAULT_MIN_VOCAB_OVERLAP_RATIO
        )

        report = {
            "default_thresholds": default_result,
            "threshold_sweep": sweep,
            "ablation": {
                "similarity_guardrail_only": {
                    k: v
                    for k, v in similarity_only.items()
                    if k != "per_query_results"
                },
                "vocabulary_guardrail_only": {
                    k: v
                    for k, v in vocabulary_only.items()
                    if k != "per_query_results"
                },
                "both_guardrails_combined": {
                    k: v for k, v in default_result.items() if k != "per_query_results"
                },
            },
        }

        out_path = _THIS_PROJECT_ROOT / "reports" / "guardrail_eval_report.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2))

        print(f"Wrote {out_path}")
        print(json.dumps(report["ablation"], indent=2))
    finally:
        pipeline.close()


if __name__ == "__main__":
    main()
