#!/usr/bin/env python3
"""Real, runnable end-to-end demonstration of the Cloud Run emulator
deploying Milestone 25's real RAG API service, run from the command line
the way a human operator would narrate a real `gcloud run` rollout:

  1. Deploy revision v1 at 100% traffic, pre-warmed with 1 instance.
  2. Send real queries against it, showing concurrency-driven autoscaling
     under simulated concurrent load (cold start on first instance,
     reuse after).
  3. Deploy revision v2 (same code here, but a real second container
     build -- in a real rollout this would be a new image) as a 20%
     canary; show the traffic split actually routing ~80/20 over many
     requests.
  4. Promote v2 to 100%.
  5. Discover (deliberately) that v2 is unhealthy by simulating a bad
     config change, and roll back to v1 -- showing v1 is still live and
     answers correctly with zero redeploy.
  6. Let the service go idle and show it scaling to zero, then show the
     next request paying a fresh cold start.

Run with:
    python3 scripts/run_deploy_demo.py
from this project's root.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from cloud_run_client import CloudRunClient  # noqa: E402
from cloud_run_service import RevisionNotReadyError  # noqa: E402
from rag_service_access import create_app  # noqa: E402

SERVICE = "rag-api"


def make_unhealthy_app():
    """Simulates a bad deploy: a container whose ``/health`` endpoint
    returns a failure, the way a real misconfigured image (bad env var,
    missing model file, crashed startup) would."""
    from flask import Flask, jsonify

    app = Flask("rag-api-broken")

    @app.get("/health")
    def health():
        return jsonify({"status": "unhealthy", "reason": "simulated bad config"}), 503

    return app


def section(title: str) -> None:
    print(f"\n{'=' * 70}\n{title}\n{'=' * 70}")


def main() -> None:
    client = CloudRunClient()

    section("1. Deploy revision v1 (real Milestone 25 RAG API), min_instances=1")
    v1 = client.deploy(
        SERVICE,
        create_app,
        concurrency=2,
        min_instances=1,
        max_instances=4,
        idle_timeout_seconds=3.0,
        cold_start_seconds=0.3,
    )
    print(f"v1 revision_id = {v1.revision_id}, status = {v1.status}")
    print(f"traffic = {v1.traffic}")

    section("2. Real query against v1 + concurrent load -> autoscaling")
    answer = client.call(
        SERVICE,
        "/query",
        method="POST",
        json={"question": "What is retrieval-augmented generation?", "n_results": 2},
    )
    print(f"status={answer.status_code} cold_start={answer.cold_start} "
          f"revision={answer.revision_id} instance={answer.instance_id}")
    print(f"answer (truncated): {str(answer.body.get('answer'))[:160]}...")

    def fire_one(i: int):
        return client.call(SERVICE, "/health")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(fire_one, range(6)))
    instance_ids = {r.instance_id for r in results}
    print(f"6 concurrent /health calls landed on {len(instance_ids)} distinct "
          f"instance(s) (concurrency=2, so >=2 expected under real overlap)")
    described = client.describe_service(SERVICE)
    print(f"service state: {described['revisions'][v1.revision_id]}")

    section("3. Deploy v2 as a 20% canary")
    v2 = client.deploy(
        SERVICE,
        create_app,
        concurrency=2,
        min_instances=1,
        max_instances=4,
        idle_timeout_seconds=3.0,
        cold_start_seconds=0.3,
        traffic_percent=20,
    )
    print(f"v2 revision_id = {v2.revision_id}")
    described = client.describe_service(SERVICE)
    print(f"traffic split = {described['traffic']}")

    n = 100
    counts = {v1.revision_id: 0, v2.revision_id: 0}
    for _ in range(n):
        r = client.call(SERVICE, "/health")
        counts[r.revision_id] += 1
    print(f"over {n} requests: v1={counts[v1.revision_id]} "
          f"({counts[v1.revision_id] / n:.0%}), v2={counts[v2.revision_id]} "
          f"({counts[v2.revision_id] / n:.0%}) -- should land near 80/20")

    section("4. Promote v2 to 100% (canary looked healthy)")
    client.update_traffic(SERVICE, {v2.revision_id: 100})
    print(f"traffic = {client.describe_service(SERVICE)['traffic']}")

    section("5. v3 deploy fails its readiness probe -> traffic stays on v2")
    try:
        client.deploy(SERVICE, make_unhealthy_app, traffic_percent=100)
    except RevisionNotReadyError as exc:
        print(f"deploy correctly rejected: {exc}")
    print(f"traffic unaffected = {client.describe_service(SERVICE)['traffic']}")

    section("5b. Separately, operator decides to roll back to v1 anyway")
    client.rollback(SERVICE, v1.revision_id)
    print(f"traffic after rollback = {client.describe_service(SERVICE)['traffic']}")
    r = client.call(SERVICE, "/health")
    print(f"post-rollback health check landed on revision {r.revision_id} "
          f"(== v1? {r.revision_id == v1.revision_id})")

    section("6a. Idle reconciliation respects the min_instances floor")
    print("sleeping 4s to cross the idle_timeout_seconds=3.0 threshold for real...")
    time.sleep(4.0)
    remaining = client.reconcile_now(SERVICE, v1.revision_id)
    print(f"instances remaining on v1 after idle reconciliation: {remaining} "
          f"(min_instances=1, so the floor holds at 1, not 0)")

    section("6b. A min_instances=0 service really does scale to zero, then cold-starts again")
    scale_to_zero = client.deploy(
        "rag-api-scale-to-zero",
        create_app,
        concurrency=2,
        min_instances=0,
        max_instances=2,
        idle_timeout_seconds=1.0,
        cold_start_seconds=0.3,
    )
    first = client.call("rag-api-scale-to-zero", "/health")
    print(f"first request: cold_start={first.cold_start}")
    print("sleeping 2s to cross idle_timeout_seconds=1.0...")
    time.sleep(2.0)
    zero_remaining = client.reconcile_now("rag-api-scale-to-zero", scale_to_zero.revision_id)
    print(f"instances remaining after idle reconciliation: {zero_remaining} "
          f"(min_instances=0 -> billed for nothing while idle)")
    second = client.call("rag-api-scale-to-zero", "/health")
    print(f"next request after scale-to-zero: cold_start={second.cold_start} "
          f"(must be True -- a brand-new instance had to spin up)")

    section("Final service description (primary rag-api service)")
    import json

    print(json.dumps(client.describe_service(SERVICE), indent=2))


if __name__ == "__main__":
    main()
