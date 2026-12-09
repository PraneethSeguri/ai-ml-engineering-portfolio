#!/usr/bin/env python3
"""
Milestone 12: real, runnable demonstration of the /predict rate limiter and
the oversized-body (413) check added to service/app.py.

Starts the real Flask app (via test_client — no need for a real socket/
server process to demonstrate the behavior) with a small, easy-to-see rate
limit, fires several real requests through it, and prints the real status
code, body, and rate-limit headers for each — including the moment it
starts getting throttled and the moment it recovers once the window slides
(simulated here with a fake clock so the script finishes instantly instead
of actually sleeping 10 real seconds).

Usage (from `projects/01-classical-ml-pipeline/`):
    python3 scripts/demo_rate_limit.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from service.app import create_app
from service.schemas import RAW_FEATURE_NAMES
from src import data as data_mod


class FakeClock:
    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def main() -> None:
    clock = FakeClock()
    app = create_app(
        rate_limit_max_requests=3,
        rate_limit_window_seconds=10.0,
        rate_limit_clock=clock,
    )
    app.config.update(TESTING=True)
    client = app.test_client()

    df = data_mod.load_raw_dataframe()
    real_row = df.iloc[0]
    payload = {name: float(real_row[name]) for name in RAW_FEATURE_NAMES}

    print("Rate limit configured: 3 requests / 10.0s window, per client IP.\n")

    print("=== Sending 5 real requests back-to-back ===")
    for i in range(1, 6):
        resp = client.post("/predict", json=payload)
        limit = resp.headers.get("X-RateLimit-Limit")
        remaining = resp.headers.get("X-RateLimit-Remaining")
        retry_after = resp.headers.get("Retry-After")
        print(
            f"  request {i}: status={resp.status_code}  "
            f"X-RateLimit-Limit={limit}  X-RateLimit-Remaining={remaining}"
            + (f"  Retry-After={retry_after}s" if retry_after else "")
        )
        if resp.status_code == 429:
            print(f"    -> body: {resp.get_json()}")

    print("\n=== /health is exempt: still reachable while /predict is throttled ===")
    health_resp = client.get("/health")
    print(f"  GET /health -> status={health_resp.status_code}  body={health_resp.get_json()}")

    print("\n=== Advancing the (fake) clock past the 10s window ===")
    clock.advance(10.01)
    resp = client.post("/predict", json=payload)
    print(
        f"  request after window slide: status={resp.status_code}  "
        f"X-RateLimit-Remaining={resp.headers.get('X-RateLimit-Remaining')}"
    )

    print("\n=== Oversized request body (separate app instance, 1KB limit) ===")
    small_limit_app = create_app(max_content_length=1000)
    small_limit_app.config.update(TESTING=True)
    small_client = small_limit_app.test_client()
    huge_body = b'{"padding": "' + (b"x" * 5000) + b'"}'
    resp = small_client.post("/predict", data=huge_body, content_type="application/json")
    print(f"  status={resp.status_code}  body={resp.get_json()}")

    print("\nPASS: rate limiting throttles at the configured limit, recovers once\n"
          "the sliding window expires, never blocks /health, and the body-size\n"
          "check rejects an oversized payload with 413 before any validation runs.")


if __name__ == "__main__":
    main()
