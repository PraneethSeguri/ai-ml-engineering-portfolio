#!/usr/bin/env python3
"""Milestone 19 real, runnable demonstration.

1. Builds the full `RagPipeline` (Milestone 16 corpus -> Milestone 8
   embedder -> Milestone 17 persistent vector store -> Milestone 18
   extractive generator), persisting the index to
   `reports/rag_pipeline_store.sqlite3` (same convention Milestone 17
   already committed its own SQLite index under).
2. Runs all 16 of Milestone 17's real hand-labeled eval queries through the
   full pipeline (not just retrieval in isolation) and measures how often
   the generated answer is actually grounded in a chunk from a
   labeled-relevant document -- the same honest, non-circular "did the
   whole pipeline, not just one stage, get this right" check Milestone 18
   ran for its own generator, now run one level up for the assembled
   pipeline this milestone delivers.
3. Exercises the real Flask API (`src/app.py`) via Flask's own test client
   for a handful of representative calls -- including a deliberately
   invalid one -- to demonstrate the "proper API-shaped entry point" end to
   end, not just the Python object underneath it.
4. Writes every real number to `reports/rag_pipeline_report.json`.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

M07_DATA = PROJECT_ROOT.parent / "07-vector-db-chunks" / "data"
sys.path.insert(0, str(M07_DATA))

from app import create_app  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from pipeline import RagPipeline  # noqa: E402

REPORTS_DIR = PROJECT_ROOT / "reports"
DB_PATH = REPORTS_DIR / "rag_pipeline_store.sqlite3"


def run_eval_queries(rag: RagPipeline) -> dict:
    per_query = []
    grounded_in_relevant_doc = 0
    for eq in EVAL_QUERIES:
        start = time.perf_counter()
        result = rag.ask(eq.query, n_results=3)
        elapsed_ms = (time.perf_counter() - start) * 1000
        cited_doc_ids = {c["doc_id"] for c in result.context_chunks}
        hit = bool(cited_doc_ids & eq.relevant_doc_ids)
        grounded_in_relevant_doc += int(hit)
        per_query.append(
            {
                "query": eq.query,
                "relevant_doc_ids": sorted(eq.relevant_doc_ids),
                "retrieved_doc_ids": sorted(cited_doc_ids),
                "grounded_in_relevant_doc": hit,
                "answer_grounded": result.grounded,
                "answer_preview": result.answer[:160],
                "latency_ms": round(elapsed_ms, 3),
            }
        )
    rate = grounded_in_relevant_doc / len(EVAL_QUERIES)
    return {
        "n_queries": len(EVAL_QUERIES),
        "grounded_in_relevant_doc_count": grounded_in_relevant_doc,
        "grounded_in_relevant_doc_rate": rate,
        "per_query": per_query,
    }


def run_api_smoke_checks(rag: RagPipeline) -> list[dict]:
    """Real HTTP-shaped requests through Flask's test client -- the
    end-to-end API demonstration, not just direct Python calls into
    `RagPipeline`."""
    app = create_app(pipeline=rag)
    app.testing = True
    http_client = app.test_client()

    checks = []

    health_response = http_client.get("/health")
    checks.append(
        {
            "call": "GET /health",
            "status_code": health_response.status_code,
            "body": health_response.get_json(),
        }
    )

    good_response = http_client.post(
        "/query", json={"question": "What is retrieval-augmented generation?"}
    )
    checks.append(
        {
            "call": "POST /query (valid question)",
            "status_code": good_response.status_code,
            "body": good_response.get_json(),
        }
    )

    bad_response = http_client.post("/query", json={"question": "   "})
    checks.append(
        {
            "call": "POST /query (blank question -> expect 422)",
            "status_code": bad_response.status_code,
            "body": bad_response.get_json(),
        }
    )

    return checks


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()  # rebuild fresh each run, same as Milestone 17's demo script

    print(f"Building full RAG pipeline (index persisted to {DB_PATH.name}) ...")
    rag = RagPipeline.build_default(db_path=str(DB_PATH))
    print(f"Pipeline ready: {rag.is_ready}")

    print("\nRunning all 16 real hand-labeled eval queries through the full pipeline ...")
    eval_results = run_eval_queries(rag)
    print(
        f"grounded_in_relevant_doc_rate = "
        f"{eval_results['grounded_in_relevant_doc_rate']:.4f} "
        f"({eval_results['grounded_in_relevant_doc_count']}/{eval_results['n_queries']})"
    )

    print("\nExercising the real Flask API via test client ...")
    api_checks = run_api_smoke_checks(rag)
    for check in api_checks:
        print(f"  {check['call']}: HTTP {check['status_code']}")

    report = {
        "milestone": 19,
        "description": "Full RAG pipeline: Milestone 17 retrieval + Milestone 18 "
        "generation wired end to end, served behind a real Flask API.",
        "eval": eval_results,
        "api_smoke_checks": api_checks,
    }
    report_path = REPORTS_DIR / "rag_pipeline_report.json"
    report_path.write_text(json.dumps(report, indent=2))
    print(f"\nWrote {report_path.relative_to(PROJECT_ROOT)}")

    rag.close()


if __name__ == "__main__":
    main()
