"""Proves the load generator achieves *real* concurrency, not just a
misleading average -- the single most important thing to verify about a
load-testing tool before trusting any number it reports.

Deliberately does not use the real Milestone 40 agent app here: that app's
true per-request latency is only a few milliseconds (see
`test_load_generator_live_agent.py`), too fast to reliably distinguish
"ran concurrently" from "ran sequentially but fast" against real OS
thread-scheduling jitter. This test instead serves a tiny, self-contained
Flask app with a `/sleep` endpoint of a known, injected duration, run
through the exact same real Werkzeug dev server + real socket + real
`requests` HTTP path as the live agent benchmark -- so the concurrency
proof is about `load_generator.run_load_test` itself, independent of which
app sits behind it.
"""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import requests
from flask import Flask, jsonify
from load_generator import run_load_test
from metrics import RequestOutcome
from werkzeug.serving import make_server

SLEEP_SECONDS = 0.2


def _build_sleep_app() -> Flask:
    app = Flask(__name__)

    @app.get("/sleep")
    def sleep_endpoint():
        time.sleep(SLEEP_SECONDS)
        return jsonify(slept_seconds=SLEEP_SECONDS)

    return app


class _SleepServer:
    """Same real-socket-in-a-background-thread shape as `live_server.
    LiveServer`, kept standalone here so this test has zero dependency on
    the (slow-to-build) real agent app."""

    def __enter__(self) -> _SleepServer:
        app = _build_sleep_app()
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self._server = make_server("127.0.0.1", port, app, threaded=True)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self._server.server_port), timeout=0.25):
                    break
            except OSError:
                time.sleep(0.01)
        return self

    def __exit__(self, *exc_info) -> None:
        self._server.shutdown()
        self._thread.join(timeout=5.0)


@pytest.fixture
def sleep_server() -> Iterator[_SleepServer]:
    with _SleepServer() as server:
        yield server


def _sleep_workload(session: requests.Session, base_url: str) -> list[RequestOutcome]:
    start = time.perf_counter()
    response = session.get(f"{base_url}/sleep", timeout=10)
    latency_ms = (time.perf_counter() - start) * 1000.0
    return [RequestOutcome(label="sleep", latency_ms=latency_ms, status_code=response.status_code, ok=response.ok)]


def test_concurrent_requests_overlap_instead_of_queueing(sleep_server):
    """20 requests, each taking SLEEP_SECONDS, at concurrency=20 must
    finish in roughly one SLEEP_SECONDS-long window if they genuinely ran
    in parallel. If `run_load_test` were secretly serializing them (e.g. a
    thread-pool bug, a shared-session bottleneck), this would instead take
    ~20 * SLEEP_SECONDS.
    """
    result = run_load_test(
        sleep_server.base_url,
        _sleep_workload,
        label="sleep_concurrent",
        concurrency=20,
        iterations_per_worker=1,
    )

    assert result.total_requests == 20
    assert result.successful == 20
    # Generous upper bound (3x one sleep) absorbs real scheduling/HTTP
    # overhead on a slow/shared CI box while still clearly separating
    # "ran in parallel" (expected ~0.2-0.4s) from "ran serially" (would be
    # ~4.0s for 20 * 0.2s).
    assert result.wall_clock_seconds < SLEEP_SECONDS * 3
    # Throughput at this concurrency must be well above what one
    # sequential worker could ever achieve (1 / SLEEP_SECONDS = 5 rps).
    assert result.throughput_rps > (1 / SLEEP_SECONDS) * 3


def test_sequential_baseline_is_meaningfully_slower_than_concurrent(sleep_server):
    """The control case: the SAME 20 requests at concurrency=1 (one worker,
    20 iterations) must take close to 20 * SLEEP_SECONDS, proving the
    concurrent result above is genuinely due to concurrency and not, say,
    the server itself answering instantly regardless of load.
    """
    result = run_load_test(
        sleep_server.base_url,
        _sleep_workload,
        label="sleep_sequential",
        concurrency=1,
        iterations_per_worker=20,
    )

    assert result.total_requests == 20
    assert result.successful == 20
    assert result.wall_clock_seconds >= SLEEP_SECONDS * 20 * 0.9  # allow 10% slack, never more lenient
    assert result.throughput_rps < (1 / SLEEP_SECONDS) * 1.5


def test_concurrency_level_changes_measured_throughput_in_the_expected_direction(sleep_server):
    """Higher concurrency against the same fixed-latency endpoint should
    yield measurably higher throughput, up to the point the endpoint's own
    fixed per-request latency dominates -- a sanity check that the
    generator's concurrency knob actually does something, run against real
    requests rather than asserted from theory.
    """
    low = run_load_test(sleep_server.base_url, _sleep_workload, label="low", concurrency=2, iterations_per_worker=3)
    high = run_load_test(sleep_server.base_url, _sleep_workload, label="high", concurrency=10, iterations_per_worker=3)

    assert high.throughput_rps > low.throughput_rps
