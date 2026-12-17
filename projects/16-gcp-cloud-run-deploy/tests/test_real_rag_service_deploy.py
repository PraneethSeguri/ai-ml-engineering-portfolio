"""The one test file in this project that deploys Milestone 25's *real*
RAG API (``create_app`` -- the actual imperative + LCEL engines, built
against Milestone 24's actual indexed corpus), not the fast fake apps
every other test file here uses. Those other tests prove the emulator's
scaling/traffic/rollback logic is correct against a controllable
app factory; this one proves the emulator actually runs the real
production artifact end to end, which is the entire point of building a
deploy emulator rather than just a generic autoscaler simulator.

Kept to a small number of real instances/requests on purpose -- each
``create_app()`` call rebuilds both real RAG engines (a few seconds of
real work), so this file is intentionally the slow one; the rest of the
suite stays fast by using fakes.
"""

from __future__ import annotations

from cloud_run_client import CloudRunClient
from rag_service_access import create_app


def test_real_rag_api_service_deploys_and_answers_a_real_query():
    client = CloudRunClient()
    result = client.deploy(
        "rag-api-prod",
        create_app,
        concurrency=4,
        min_instances=1,
        max_instances=2,
        cold_start_seconds=0.0,  # don't pad the test suite's wall-clock time
        readiness_path="/health",
    )
    assert result.status == "ready"

    health = client.call("rag-api-prod", "/health")
    assert health.status_code == 200
    assert health.body["status"] == "ok"
    assert set(health.body["engines"]) == {"imperative", "lcel"}

    query = client.call(
        "rag-api-prod",
        "/query",
        method="POST",
        json={"question": "What is retrieval-augmented generation?", "n_results": 2},
    )
    assert query.status_code == 200
    assert "answer" in query.body
    assert isinstance(query.body.get("sources"), list)
    assert len(query.body["sources"]) >= 1


def test_real_rag_api_canary_rollout_then_rollback_between_two_real_revisions():
    client = CloudRunClient()
    v1 = client.deploy(
        "rag-api-prod-canary",
        create_app,
        min_instances=1,
        cold_start_seconds=0.0,
    )
    v2 = client.deploy(
        "rag-api-prod-canary",
        create_app,
        min_instances=1,
        cold_start_seconds=0.0,
        traffic_percent=50,
    )
    described = client.describe_service("rag-api-prod-canary")
    assert described["traffic"] == {v1.revision_id: 50, v2.revision_id: 50}

    # Simulate production traffic hitting both revisions, both answering
    # the exact same real query for real.
    seen_revisions = set()
    for _ in range(6):
        r = client.call(
            "rag-api-prod-canary",
            "/query",
            method="POST",
            json={"question": "What is a vector database?", "n_results": 2},
        )
        assert r.status_code == 200
        seen_revisions.add(r.revision_id)

    # Roll back to v1 -- v2 is still a known, ready revision, just not
    # taking traffic anymore.
    client.rollback("rag-api-prod-canary", v1.revision_id)
    described = client.describe_service("rag-api-prod-canary")
    assert described["traffic"] == {v1.revision_id: 100}
    r = client.call("rag-api-prod-canary", "/health")
    assert r.revision_id == v1.revision_id
