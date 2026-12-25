#!/usr/bin/env python3
"""Milestone 44: runs the real benchmark and writes
`reports/load_test_report.json` -- real measured numbers from a real
server under real concurrent HTTP load, not estimates.

Scenarios run:
  1. Baseline (`/health`, no agent/tool work) at concurrency 1/5/10/25/50 --
     isolates pure HTTP + Flask + rate-limiter-bypass overhead from real
     agent compute time.
  2. Calculator conversations (routes through the real, cheap
     `CalculatorTool`) at the same concurrency levels.
  3. RAG conversations (routes through the real Milestone 25 RAG pipeline,
     the most expensive real tool call in this repo) at the same
     concurrency levels.
  4. Mixed conversations (one calculator + one RAG turn per session) at
     the same concurrency levels.
  5. A dedicated rate-limit scenario at the API's real default limit (60
     requests / 60s), showing exactly how a burst beyond that limit is
     handled (real 429s, not a timeout or crash).

All five run against one real `LiveServer` instance per section (built
with real tools -- the real RAG pipeline is built exactly once and reused
across every concurrency level in sections 1-4, matching how this API is
actually deployed: real shared process-wide tools, not rebuilt per
request).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M29_ROOT = PORTFOLIO_ROOT / "29-agent-api-service"
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(M29_ROOT / "src"))

from conversational_api_access import CalculatorTool, MultiToolPlanner, RagQueryTool  # noqa: E402
from live_server import LiveServer  # noqa: E402
from load_generator import run_load_test  # noqa: E402
from scenarios import (  # noqa: E402
    calculator_workload,
    health_check_workload,
    mixed_workload,
    rag_workload,
)

CONCURRENCY_LEVELS = [1, 5, 10, 25, 50]
ITERATIONS_PER_WORKER = 4

# Milestone 40's own real default for the deployed API -- used verbatim
# (not loosened) for the dedicated rate-limit scenario, so that scenario's
# numbers describe the API as it actually ships.
DEFAULT_RATE_LIMIT_MAX_REQUESTS = 60
DEFAULT_RATE_LIMIT_WINDOW_SECONDS = 60.0

WORKLOADS = {
    "health_check": health_check_workload,
    "calculator_conversation": calculator_workload,
    "rag_conversation": rag_workload,
    "mixed_conversation": mixed_workload,
}


def build_real_tools() -> dict:
    print("Building real tools (RagQueryTool builds the real Milestone 25 RAG pipeline)...")
    t0 = time.perf_counter()
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }
    print(f"  tools built in {time.perf_counter() - t0:.3f}s")
    return tools


def run_main_sweep(tools: dict) -> list[dict]:
    results: list[dict] = []
    with LiveServer(
        tools=dict(tools),
        # Deliberately high, not disabled: a throughput ceiling this far
        # above anything these concurrency levels can reach (max possible
        # real traffic here is 50 workers * 4 iters * up to 4 calls =
        # 800 requests per scenario, well under 100,000/60s) means these
        # sweeps measure real agent/HTTP capacity, not the rate limiter --
        # that is section 5's job, with the API's real default limit.
        rate_limit_max_requests=100_000,
        rate_limit_window_seconds=60.0,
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


def run_rate_limit_scenario(tools: dict) -> dict:
    print("Running dedicated rate-limit scenario (real default limit: " f"{DEFAULT_RATE_LIMIT_MAX_REQUESTS}/{DEFAULT_RATE_LIMIT_WINDOW_SECONDS:.0f}s) ...")
    with LiveServer(
        tools=dict(tools),
        rate_limit_max_requests=DEFAULT_RATE_LIMIT_MAX_REQUESTS,
        rate_limit_window_seconds=DEFAULT_RATE_LIMIT_WINDOW_SECONDS,
    ) as server:
        # A burst well beyond the real default limit, all within one
        # rate-limit window, so the API's real burst-handling behavior
        # (not just its steady-state throughput) is measured.
        result = run_load_test(
            server.base_url,
            calculator_workload,
            label="rate_limit_burst",
            concurrency=20,
            iterations_per_worker=2,  # up to 20*2*4 = 160 real requests vs. a limit of 60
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
    tools = build_real_tools()
    sweep_results = run_main_sweep(tools)
    rate_limit_result = run_rate_limit_scenario(tools)

    report = {
        "generated_at_unix": time.time(),
        "concurrency_levels": CONCURRENCY_LEVELS,
        "iterations_per_worker": ITERATIONS_PER_WORKER,
        "sweep_results": sweep_results,
        "rate_limit_scenario": rate_limit_result,
    }

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    out_path = reports_dir / "load_test_report.json"
    out_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    main()
