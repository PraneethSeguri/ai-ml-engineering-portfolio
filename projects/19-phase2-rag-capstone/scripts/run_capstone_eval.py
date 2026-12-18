"""Milestone 30 -- real, end-to-end capstone evaluation.

Reuses Milestone 29's own real 31-query labeled eval set (16 in-domain +
15 out-of-domain questions) unchanged, and runs it twice through
`CapstoneRagPipeline`:

1. **Cold pass** -- every question asked once, measuring the same
   refuse/answer precision/recall/F1 Milestone 29's own eval script
   measures, now through the *combined* capstone (so this is a real
   regression check: wrapping `GuardrailedRagPipeline` in a query cache
   must not change a single guardrail verdict).
2. **Warm pass** -- the exact same 31 questions asked again, to measure
   the real cache-hit rate and the real wall-clock speedup caching gives
   (Milestone 24's own stated goal: "a true repeat ... is genuinely free
   the second time").

Then exercises the one genuinely new capstone capability Milestones
16-29 never wired together: enqueuing + processing a new document
through the real Milestone 26 SQS queue, and re-measuring retrieval
before/after to produce real evidence for this project's "Known
limitations" section (not an assumed one).

Output: `reports/capstone_eval_report.json`, read directly by this
project's README and PROGRESS.md entry -- every number quoted there
comes from this file, not from memory.
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(_SRC))

from capstone_pipeline import CapstoneRagPipeline  # noqa: E402

# Milestone 29's own real, hand-built eval set, imported unchanged.
_M18_DATA = Path(__file__).resolve().parents[2] / "18-rag-guardrails" / "data"
sys.path.insert(0, str(_M18_DATA))
from guardrail_eval_queries import IN_DOMAIN_QUERIES, OUT_OF_DOMAIN_QUERIES  # noqa: E402


@dataclass
class _EvalQuery:
    question: str
    in_domain: bool


GUARDRAIL_EVAL_QUERIES: list[_EvalQuery] = [
    _EvalQuery(question=q, in_domain=True) for q in IN_DOMAIN_QUERIES
] + [_EvalQuery(question=q, in_domain=False) for q in OUT_OF_DOMAIN_QUERIES]


def _classify(expected_in_domain: bool, refused: bool) -> str:
    if expected_in_domain and not refused:
        return "true_positive"  # correctly answered
    if expected_in_domain and refused:
        return "false_refusal"  # should have answered, refused instead
    if not expected_in_domain and refused:
        return "true_refusal"  # correctly refused
    return "false_answer"  # should have refused, answered instead


def run_cold_and_warm_passes(pipeline: CapstoneRagPipeline) -> dict:
    cold_results = []
    cold_start = time.perf_counter()
    for q in GUARDRAIL_EVAL_QUERIES:
        t0 = time.perf_counter()
        result = pipeline.ask(q.question)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        cold_results.append(
            {
                "question": q.question,
                "expected_in_domain": q.in_domain,
                "refused": result["refused"],
                "classification": _classify(q.in_domain, result["refused"]),
                "elapsed_ms": round(elapsed_ms, 3),
            }
        )
    cold_elapsed_s = time.perf_counter() - cold_start
    cold_real_ask_calls = pipeline.stats.real_ask_calls

    warm_results = []
    warm_start = time.perf_counter()
    for q in GUARDRAIL_EVAL_QUERIES:
        t0 = time.perf_counter()
        result = pipeline.ask(q.question)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        warm_results.append(
            {
                "question": q.question,
                "refused": result["refused"],
                "elapsed_ms": round(elapsed_ms, 3),
            }
        )
    warm_elapsed_s = time.perf_counter() - warm_start
    warm_real_ask_calls = pipeline.stats.real_ask_calls - cold_real_ask_calls

    tp = sum(1 for r in cold_results if r["classification"] == "true_positive")
    tr = sum(1 for r in cold_results if r["classification"] == "true_refusal")
    fr = sum(1 for r in cold_results if r["classification"] == "false_refusal")
    fa = sum(1 for r in cold_results if r["classification"] == "false_answer")
    n_in_domain = sum(1 for q in GUARDRAIL_EVAL_QUERIES if q.in_domain)
    n_out_domain = len(GUARDRAIL_EVAL_QUERIES) - n_in_domain

    answer_precision = tp / (tp + fa) if (tp + fa) else None
    answer_recall = tp / n_in_domain if n_in_domain else None
    refuse_precision = tr / (tr + fr) if (tr + fr) else None
    refuse_recall = tr / n_out_domain if n_out_domain else None

    cold_avg_ms = sum(r["elapsed_ms"] for r in cold_results) / len(cold_results)
    warm_avg_ms = sum(r["elapsed_ms"] for r in warm_results) / len(warm_results)

    return {
        "n_queries": len(GUARDRAIL_EVAL_QUERIES),
        "n_in_domain": n_in_domain,
        "n_out_domain": n_out_domain,
        "cold_pass": {
            "total_elapsed_s": round(cold_elapsed_s, 4),
            "avg_elapsed_ms_per_query": round(cold_avg_ms, 4),
            "real_ask_calls": cold_real_ask_calls,
            "true_positive": tp,
            "true_refusal": tr,
            "false_refusal": fr,
            "false_answer": fa,
            "answer_precision": answer_precision,
            "answer_recall": answer_recall,
            "refuse_precision": refuse_precision,
            "refuse_recall": refuse_recall,
        },
        "warm_pass": {
            "total_elapsed_s": round(warm_elapsed_s, 4),
            "avg_elapsed_ms_per_query": round(warm_avg_ms, 4),
            "real_ask_calls_beyond_cold_pass": warm_real_ask_calls,
            "all_refusal_verdicts_match_cold_pass": all(
                c["refused"] == w["refused"] for c, w in zip(cold_results, warm_results)
            ),
        },
        "speedup_factor_avg_latency": (
            round(cold_avg_ms / warm_avg_ms, 2) if warm_avg_ms > 0 else None
        ),
        "per_query": cold_results,
    }


def run_ingestion_demo(pipeline: CapstoneRagPipeline) -> dict:
    """A real before/after check of async ingestion against *real*
    corpus vocabulary (not an invented out-of-vocabulary term), to
    produce honest evidence for the README's documented trade-off."""
    question = "What does a pooling layer do to overfitting?"
    before = pipeline.ask(question)

    pipeline.ingest_document(
        {
            "doc_id": "eval-pooling-doc",
            "title": "Pooling Layers",
            "source": "capstone-eval",
            "text": (
                "A pooling layer reduces the spatial size of a model's "
                "feature maps. Pooling also helps control overfitting by "
                "reducing the number of parameters the training process "
                "has to learn from the data."
            ),
        }
    )
    consume_result = pipeline.process_ingestion_queue()
    after = pipeline.ask(question)

    novel_vocab_question = "What does the zorblax protocol synchronize?"
    pipeline.ingest_document(
        {
            "doc_id": "eval-novel-vocab-doc",
            "title": "Zorblax Protocol Notes",
            "source": "capstone-eval",
            "text": (
                "The zorblax protocol synchronizes flibberwidgets across "
                "a quantig lattice using hextuple frobnication."
            ),
        }
    )
    novel_consume_result = pipeline.process_ingestion_queue()
    novel_after = pipeline.ask(novel_vocab_question)

    return {
        "overlapping_vocabulary_case": {
            "question": question,
            "before_ingest_sources": before["sources"],
            "document_ids_ingested": consume_result.document_ids_ingested,
            "chunks_added": consume_result.chunks_produced,
            "after_ingest_refused": after["refused"],
            "after_ingest_sources": after["sources"],
            "worked_as_expected": (
                not after["refused"] and "Pooling Layers" in after["sources"]
            ),
        },
        "fully_novel_vocabulary_case": {
            "question": novel_vocab_question,
            "document_ids_ingested": novel_consume_result.document_ids_ingested,
            "chunks_added": novel_consume_result.chunks_produced,
            "after_ingest_refused": novel_after["refused"],
            "known_limitation_reproduced": novel_after["refused"] is True,
        },
    }


def main() -> None:
    pipeline = CapstoneRagPipeline.build_default()
    try:
        eval_report = run_cold_and_warm_passes(pipeline)
        ingestion_report = run_ingestion_demo(pipeline)
    finally:
        pass

    report = {
        "guardrail_eval": eval_report,
        "ingestion_demo": ingestion_report,
        "final_stats": pipeline.stats.to_dict(),
        "final_cache_stats": pipeline.cache_stats(),
    }
    pipeline.close()

    out_path = Path(__file__).resolve().parents[1] / "reports" / "capstone_eval_report.json"
    out_path.parent.mkdir(exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2))

    cp = eval_report["cold_pass"]
    wp = eval_report["warm_pass"]
    print(f"Queries evaluated: {eval_report['n_queries']}")
    print(
        f"Cold pass: answer_precision={cp['answer_precision']:.3f} "
        f"answer_recall={cp['answer_recall']:.3f} "
        f"refuse_precision={cp['refuse_precision']:.3f} "
        f"refuse_recall={cp['refuse_recall']:.3f}"
    )
    print(
        f"Cold avg latency: {cp['avg_elapsed_ms_per_query']:.3f}ms/query "
        f"({cp['real_ask_calls']} real ask() calls)"
    )
    print(
        f"Warm avg latency: {wp['avg_elapsed_ms_per_query']:.3f}ms/query "
        f"({wp['real_ask_calls_beyond_cold_pass']} additional real ask() calls "
        f"-- should be 0)"
    )
    print(f"Speedup factor (avg latency): {eval_report['speedup_factor_avg_latency']}x")
    print(f"Refusal verdicts stable cold->warm: {wp['all_refusal_verdicts_match_cold_pass']}")
    print()
    overlap = ingestion_report["overlapping_vocabulary_case"]
    novel = ingestion_report["fully_novel_vocabulary_case"]
    print(f"Ingestion (overlapping vocab) worked as expected: {overlap['worked_as_expected']}")
    print(f"Ingestion (novel vocab) known limitation reproduced: {novel['known_limitation_reproduced']}")
    print(f"\nFull report written to {out_path}")


if __name__ == "__main__":
    main()
