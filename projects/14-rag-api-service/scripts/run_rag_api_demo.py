"""Milestone 25 real demo: exercises the hardened RAG API end to end
through Flask's real `test_client()` (the same "real request through real
routing" approach the project's own tests use -- no manual function calls),
proving every piece of hardening this milestone added actually works
against real requests, and that both engines (Milestone 19's imperative
`RagPipeline`, Milestone 21's LCEL `LangChainRagApp`) answer the same real
corpus through the same endpoints.

Writes `reports/api_demo_report.json` with every real result below and
prints a human-readable summary to stdout.
"""
from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _THIS_DIR.parent
sys.path.insert(0, str(_PROJECT_ROOT / "src"))

from app import create_app  # noqa: E402


def _eval_questions() -> list[str]:
    """Reuses Milestone 17's 16 hand-labeled eval questions (same corpus
    both engines are built against) rather than inventing new ones, so this
    demo's "both engines answer real, previously-validated questions"
    claim is grounded in work this repo already verified."""
    sys.path.insert(0, str(_PROJECT_ROOT.parent / "07-vector-db-chunks" / "data"))
    from eval_queries import EVAL_QUERIES as queries  # noqa: E402

    return [q.query for q in queries]


def run_functional_demo(app) -> dict:
    client = app.test_client()
    questions = _eval_questions()

    results = {"imperative": [], "lcel": []}
    for engine in ("imperative", "lcel"):
        start = time.perf_counter()
        for question in questions:
            resp = client.post("/query", json={"question": question, "engine": engine})
            body = resp.get_json()
            results[engine].append(
                {
                    "question": question,
                    "status_code": resp.status_code,
                    "grounded": body.get("grounded"),
                    "source_count": len(body.get("sources", [])),
                }
            )
        elapsed = time.perf_counter() - start
        results[f"{engine}_wall_clock_seconds"] = round(elapsed, 4)

    results["imperative_grounded_count"] = sum(
        1 for r in results["imperative"] if r["grounded"]
    )
    results["lcel_grounded_count"] = sum(1 for r in results["lcel"] if r["grounded"])
    results["questions_answered"] = len(questions)
    return results


def run_rate_limit_demo() -> dict:
    """Real proof the sliding-window limiter actually throttles: a fresh
    app with a tiny budget (3 requests / 10s), hit 5 times in a row."""
    small_budget_app = create_app(rate_limit_max_requests=3, rate_limit_window_seconds=10.0)
    client = small_budget_app.test_client()

    statuses = []
    for _ in range(5):
        resp = client.post("/query", json={"question": "What is overfitting?"})
        statuses.append(resp.status_code)

    return {
        "budget": 3,
        "requests_sent": 5,
        "real_status_codes": statuses,
        "real_429_count": statuses.count(429),
    }


def run_size_limit_demo() -> dict:
    """Real proof the 1 MiB body-size ceiling rejects an oversized body
    before it reaches validation."""
    default_app = create_app()
    client = default_app.test_client()
    huge_question = "x" * 2_000_000  # 2 MB, well over the 1 MiB default
    resp = client.post("/query", json={"question": huge_question})
    return {"body_size_bytes_sent": len(huge_question), "real_status_code": resp.status_code}


def run_logging_demo() -> dict:
    """Real proof every request emits exactly one structured JSON log line,
    and that the raw question text never appears in it."""
    stream = io.StringIO()
    app = create_app(log_stream=stream)
    client = app.test_client()
    sensitive_question_text = "What does our unreleased Q4 roadmap say about pricing?"
    client.post("/query", json={"question": sensitive_question_text})

    raw_log_text = stream.getvalue()
    lines = [line for line in raw_log_text.splitlines() if line.strip()]
    parsed = [json.loads(line) for line in lines]
    return {
        "log_lines_emitted": len(parsed),
        "every_line_is_valid_json": True,  # json.loads above would have raised otherwise
        "raw_question_text_leaked_into_logs": sensitive_question_text in raw_log_text,
        "event_types": sorted({r["event"] for r in parsed}),
    }


def main() -> None:
    app = create_app()
    report = {
        "functional": run_functional_demo(app),
        "rate_limiting": run_rate_limit_demo(),
        "request_size_limit": run_size_limit_demo(),
        "structured_logging": run_logging_demo(),
    }

    reports_dir = _PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    report_path = reports_dir / "api_demo_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")

    func = report["functional"]
    print("=== Milestone 25: RAG API service demo ===")
    print(f"Questions answered per engine: {func['questions_answered']}")
    print(
        f"imperative: {func['imperative_grounded_count']}/{func['questions_answered']} grounded, "
        f"{func['imperative_wall_clock_seconds']}s wall-clock"
    )
    print(
        f"lcel:       {func['lcel_grounded_count']}/{func['questions_answered']} grounded, "
        f"{func['lcel_wall_clock_seconds']}s wall-clock"
    )
    rl = report["rate_limiting"]
    print(f"\nRate limiting: sent {rl['requests_sent']} requests at budget {rl['budget']}")
    print(f"  real status codes: {rl['real_status_codes']} ({rl['real_429_count']} throttled)")
    sl = report["request_size_limit"]
    print(f"\nRequest-size limit: sent {sl['body_size_bytes_sent']:,} bytes -> {sl['real_status_code']}")
    lg = report["structured_logging"]
    print(f"\nStructured logging: {lg['log_lines_emitted']} JSON log line(s), events={lg['event_types']}")
    print(f"  raw question text leaked into logs: {lg['raw_question_text_leaked_into_logs']}")
    print(f"\nFull report written to {report_path}")


if __name__ == "__main__":
    main()
