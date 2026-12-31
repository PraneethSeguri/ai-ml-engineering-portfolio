#!/usr/bin/env python3
"""Milestone 55 -- runs the real benchmark and writes
`reports/capstone_load_test_report.json`: real measured numbers from a
real `capstone_service` Flask app, behind a real Werkzeug dev server, hit
with real concurrent HTTP traffic over a real localhost socket. Nothing
here is estimated -- these numbers are the direct input to this
milestone's cost-awareness analysis in the project README.

Scenarios run, at concurrency 1/5/10/20 (`ITERATIONS_PER_WORKER` requests
per worker, per concurrency level):
  1. `health` -- `GET /health`, no graph traversal. Isolates pure
     HTTP + Flask + rate-limiter-bypass overhead from real per-route
     compute time.
  2. `calculate` -- the cheapest real graph route (arithmetic only).
  3. `chitchat` -- the fallback route (fixed reply, still a full
     security_gate -> route -> act -> audit_output traversal).
  4. `diagnosis` -- routes through Project 01's real trained classifier
     (`DiagnosisTool`).
  5. `research_question` -- routes through the real Milestone 45 RAG
     pipeline -- the most expensive real per-request compute in this
     graph (embedding + retrieval + generation + an independent
     guardrail scan), so this is the scenario most load-bearing for the
     cost-awareness analysis.

Concurrency is capped lower than Milestone 44's own agent-API sweep
(`[1, 5, 10, 25, 50]`) at `[1, 5, 10, 20]` deliberately: this graph's
`research_question`/`diagnosis` routes do real, synchronous, CPU-bound
work per request (TF-IDF/SVD retrieval, a real sklearn `.predict_proba`
call) rather than the agent API's mostly-I/O-bound tool calls, so the same
sandbox CPU saturates at a lower concurrency -- the report's own
`error_rate`/latency-blowup numbers make this limit visible directly
rather than needing to be asserted in prose.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M33_SRC = PORTFOLIO_ROOT / "33-agent-api-load-test" / "src"
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
sys.path.insert(0, str(M33_SRC))

from capstone_live_server import CapstoneLiveServer  # noqa: E402
from capstone_load_scenarios import (  # noqa: E402
    calculate_workload,
    chitchat_workload,
    diagnosis_workload,
    health_check_workload,
    research_question_workload,
)
from load_generator import run_load_test  # noqa: E402

CONCURRENCY_LEVELS = [1, 5, 10, 20]
ITERATIONS_PER_WORKER = 3

# Deliberately matches Milestone 53's own real default (`service/app.py`'s
# `DEFAULT_RATE_LIMIT_MAX_REQUESTS`/`_WINDOW_SECONDS`) -- run as a
# dedicated scenario, at the rate limit the API actually ships with, same
# as Milestone 44's own section 5.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

WORKLOADS = {
    "health": health_check_workload,
    "calculate": calculate_workload,
    "chitchat": chitchat_workload,
    "diagnosis": diagnosis_workload,
    "research_question": research_question_workload,
}


def run_main_sweep() -> list[dict]:
    results: list[dict] = []
    # Deliberately high, not disabled: a ceiling this far above anything
    # these concurrency levels can reach (max real traffic here is 20
    # workers * 3 iters * up to 2 calls = 120 requests per scenario, well
    # under 100,000/60s) means this sweep measures real graph/HTTP
    # capacity, not the rate limiter -- that's the dedicated scenario
    # below, with the API's real default limit.
    with CapstoneLiveServer(
        rate_limit_max_requests=100_000, rate_limit_window_seconds=60.0
    ) as server:
        for workload_name, workload_fn in WORKLOADS.items():
            for concurrency in CONCURRENCY_LEVELS:
                print(f"Running {workload_name} @ concurrency={concurrency} ...")
                result = run_load_test(
                    server.base_url,
                    workload_fn,
                    label=workload_name,
                    concurrency=concurrency,
                    iterations_per_worker=ITERATIONS_PER_WORKER,
                )
                payload = result.to_dict()
                payload["workload"] = workload_name
                results.append(payload)
                print(
                    f"  -> {payload['total_requests']} reqs, "
                    f"{payload['throughput_rps']} rps, "
                    f"p50={payload['latency_ms']['p50']}ms "
                    f"p99={payload['latency_ms']['p99']}ms "
                    f"errors={payload['failed']}"
                )
    return results


def run_rate_limit_scenario() -> dict:
    print(
        "Running dedicated rate-limit scenario (real default limit: "
        f"{DEFAULT_RATE_LIMIT_MAX_REQUESTS}/{DEFAULT_RATE_LIMIT_WINDOW_SECONDS:.0f}s) ..."
    )
    with CapstoneLiveServer(
        rate_limit_max_requests=DEFAULT_RATE_LIMIT_MAX_REQUESTS,
        rate_limit_window_seconds=DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    ) as server:
        # A burst well beyond the real default limit, all within one
        # rate-limit window, so the API's real burst-handling behavior
        # (not just its steady-state throughput) is measured.
        result = run_load_test(
            server.base_url,
            calculate_workload,
            label="rate_limit_burst",
            concurrency=10,
            iterations_per_worker=8,  # 80 real requests vs. a limit of 60
        )
    payload = result.to_dict()
    payload["workload"] = "rate_limit_burst"
    payload["configured_rate_limit"] = {
        "max_requests": DEFAULT_RATE_LIMIT_MAX_REQUESTS,
        "window_seconds": DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    }
    print(
        f"  -> {payload['total_requests']} reqs attempted, "
        f"{payload['status_code_counts'].get(429, 0)} got HTTP 429, "
        f"{payload['successful']} succeeded"
    )
    return payload


def main() -> None:
    t0 = time.perf_counter()
    sweep_results = run_main_sweep()
    rate_limit_result = run_rate_limit_scenario()
    print(f"\nTotal benchmark wall-clock time: {time.perf_counter() - t0:.1f}s")

    report = {
        "generated_at_unix": time.time(),
        "concurrency_levels": CONCURRENCY_LEVELS,
        "iterations_per_worker": ITERATIONS_PER_WORKER,
        "sweep_results": sweep_results,
        "rate_limit_scenario": rate_limit_result,
    }

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    out_path = reports_dir / "capstone_load_test_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
