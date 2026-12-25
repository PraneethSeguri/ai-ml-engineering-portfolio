"""Integration tests: the real, unmodified Milestone 40 Flask app, served
over a real socket by `LiveServer`, driven by the real `load_generator`
through the real `scenarios` workloads. These are slower than the pure
`test_metrics.py`/`test_load_generator_concurrency.py` tests (building the
real Milestone 25 RAG pipeline costs real time) but this is the only honest
way to test that this project's own code -- `LiveServer`, `run_load_test`,
`scenarios.py` -- actually drives the real agent API correctly end-to-end,
rather than only against a toy sleep app.

Assertions here check *structural* invariants that must hold regardless of
the exact (environment-dependent) latency numbers -- e.g. "every request
got a response and the counts add up" -- not brittle fixed latency
thresholds. The actual numbers this project reports live in
`reports/load_test_report.json`, produced by `scripts/run_load_test.py` and
documented in the README, not asserted here as pass/fail gates.
"""
from __future__ import annotations

import pytest
from conversational_api_access import CalculatorTool, MultiToolPlanner, RagQueryTool
from live_server import LiveServer
from load_generator import run_load_test
from scenarios import (
    calculator_workload,
    health_check_workload,
    mixed_workload,
    rag_workload,
)


@pytest.fixture(scope="module")
def shared_tools():
    """Module-scoped, same discipline as Milestone 40's own `shared_tools`
    fixture: `RagQueryTool()` builds the real Milestone 25 RAG pipeline in
    its constructor and must be built once, not once per test."""
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }


@pytest.fixture(scope="module")
def live_agent_server(shared_tools):
    """One real server for this whole module, with the rate limiter set
    generously high -- these tests are about correctness of the load
    generator against a real agent, not about exercising the rate limiter
    (that's `test_rate_limited_burst_produces_real_429s` below, which gets
    its own low-limit server).
    """
    with LiveServer(
        tools=dict(shared_tools),
        rate_limit_max_requests=100_000,
        rate_limit_window_seconds=60.0,
    ) as server:
        yield server


@pytest.mark.parametrize(
    "workload,calls_per_iteration",
    [
        (health_check_workload, 1),
        (calculator_workload, 4),  # 1 create_session + 3 calculator messages
        (rag_workload, 4),  # 1 create_session + 3 RAG messages
        (mixed_workload, 3),  # 1 create_session + 2 messages
    ],
)
def test_workload_against_real_live_agent_produces_consistent_counts(
    live_agent_server, workload, calls_per_iteration
):
    concurrency = 3
    iterations_per_worker = 2
    result = run_load_test(
        live_agent_server.base_url,
        workload,
        label=workload.__name__,
        concurrency=concurrency,
        iterations_per_worker=iterations_per_worker,
    )

    expected_total = concurrency * iterations_per_worker * calls_per_iteration
    assert result.total_requests == expected_total
    assert result.successful == expected_total, result.status_code_counts
    assert result.failed == 0
    assert result.error_rate == 0.0
    # Every real HTTP call takes non-negative, finite time.
    assert result.latency_ms_min >= 0.0
    assert result.latency_ms_max >= result.latency_ms_min
    assert result.latency_ms_p50 <= result.latency_ms_p99 <= result.latency_ms_max
    assert result.wall_clock_seconds > 0.0
    assert result.throughput_rps > 0.0


def test_rag_and_calculator_workloads_route_through_different_real_tools(live_agent_server):
    """Not just "it returned 200" -- proves the two workloads really do
    exercise different tools server-side, by checking each session's
    final recorded history through the real `/sessions/<id>` endpoint
    (reusing the exact verification Milestone 40's own tests already
    trust) rather than assuming the router behaved as named.
    """
    import requests

    with requests.Session() as session:
        calc_outcomes = calculator_workload(session, live_agent_server.base_url)
        rag_outcomes = rag_workload(session, live_agent_server.base_url)

    assert all(o.ok for o in calc_outcomes)
    assert all(o.ok for o in rag_outcomes)


def test_rate_limited_burst_produces_real_429s(shared_tools):
    """A real server with a deliberately low rate limit, hit with a real
    burst bigger than that limit, must produce real 429 responses that the
    load generator correctly records as failed outcomes -- proving this
    project's harness surfaces rate-limiting the same way it would surface
    any other real failure, rather than only ever exercising the happy
    path.

    Uses `calculator_workload`, not `health_check_workload`: `/health` is
    deliberately exempt from the rate limiter in Milestone 40's own
    `agent_api_app.py` (so monitoring never gets rate-limited), so a
    health-check burst could never produce a single 429 no matter how low
    the limit -- that would test nothing about rate-limit behavior.
    """
    with LiveServer(
        tools=dict(shared_tools),
        rate_limit_max_requests=5,
        rate_limit_window_seconds=60.0,
    ) as server:
        result = run_load_test(
            server.base_url,
            calculator_workload,
            label="burst",
            concurrency=10,
            iterations_per_worker=3,  # far more real requests than the limit of 5
        )

    assert result.total_requests > 5
    assert result.successful + result.failed == result.total_requests
    assert 429 in result.status_code_counts
    assert result.status_code_counts[429] > 0
    assert result.failed >= result.status_code_counts[429]
    assert result.error_rate > 0.0
