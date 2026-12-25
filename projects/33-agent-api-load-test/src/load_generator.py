"""Real concurrent HTTP load generator for the Milestone 40 agent API.

Drives genuine traffic -- real TCP connections, real HTTP requests via the
`requests` library, real OS thread scheduling via
`concurrent.futures.ThreadPoolExecutor` -- against a `LiveServer` (see
`live_server.py`). Nothing here is simulated: every `RequestOutcome` it
produces comes from a real response (or a real network/timeout exception)
to a real request.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from metrics import LoadTestResult, RequestOutcome, aggregate

Workload = Callable[[requests.Session, str], list[RequestOutcome]]
"""A workload function receives a per-worker `requests.Session` (so TCP
connections are reused within a worker, the same way a real client would)
and the server's `base_url`, and returns the `RequestOutcome` records for
everything it did (it may make more than one HTTP call -- e.g. "create a
session, then send 3 chat turns" is one workload invocation producing 4
outcomes)."""


def timed_request(
    session: requests.Session,
    label: str,
    method: str,
    url: str,
    **kwargs,
) -> RequestOutcome:
    """Issues one real HTTP request and times it with a monotonic clock.

    A network-level failure (connection refused/reset, timeout) is caught
    and recorded as a failed outcome rather than raised, so one dropped
    connection under heavy concurrency doesn't abort the whole benchmark
    run -- the same posture a real load-testing tool takes.
    """
    start = time.perf_counter()
    try:
        response = session.request(method, url, timeout=30, **kwargs)
        latency_ms = (time.perf_counter() - start) * 1000.0
        return RequestOutcome(
            label=label,
            latency_ms=latency_ms,
            status_code=response.status_code,
            ok=response.ok,
        )
    except requests.RequestException as exc:
        latency_ms = (time.perf_counter() - start) * 1000.0
        return RequestOutcome(
            label=label,
            latency_ms=latency_ms,
            status_code=0,
            ok=False,
            error=str(exc),
        )


def run_load_test(
    base_url: str,
    workload: Workload,
    *,
    label: str,
    concurrency: int,
    iterations_per_worker: int,
) -> LoadTestResult:
    """Runs `workload` `concurrency * iterations_per_worker` times total,
    spread across a real `ThreadPoolExecutor` of `concurrency` workers,
    each looping `iterations_per_worker` times sequentially on its own
    `requests.Session` -- the standard "N concurrent virtual users, each
    firing requests back-to-back" load-test shape.

    Returns one aggregated `LoadTestResult` over every real outcome from
    every worker. Wall-clock time is measured around the *entire* executor
    run, so `throughput_rps` reflects genuine overlap between workers, not
    a sum of independently-timed sequential runs.
    """
    if concurrency < 1:
        raise ValueError("concurrency must be >= 1")
    if iterations_per_worker < 1:
        raise ValueError("iterations_per_worker must be >= 1")

    def _worker_run() -> list[RequestOutcome]:
        outcomes: list[RequestOutcome] = []
        with requests.Session() as session:
            for _ in range(iterations_per_worker):
                outcomes.extend(workload(session, base_url))
        return outcomes

    start = time.perf_counter()
    all_outcomes: list[RequestOutcome] = []
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = [executor.submit(_worker_run) for _ in range(concurrency)]
        for future in as_completed(futures):
            all_outcomes.extend(future.result())
    wall_clock_seconds = time.perf_counter() - start

    return aggregate(
        label=label,
        concurrency=concurrency,
        outcomes=all_outcomes,
        wall_clock_seconds=wall_clock_seconds,
    )


__all__ = ["Workload", "run_load_test", "timed_request"]
