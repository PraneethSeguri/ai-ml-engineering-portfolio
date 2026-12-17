from __future__ import annotations

import pytest
from cloud_run_client import CloudRunClient
from cloud_run_service import InvalidTrafficSplitError, RevisionNotReadyError
from fake_apps import make_counting_app_factory


def test_deploy_then_call_round_trips_through_the_gcloud_shaped_client():
    client = CloudRunClient()
    result = client.deploy(
        "rag-api", make_counting_app_factory([0]), concurrency=5, max_instances=3
    )
    assert result.status == "ready"
    assert result.traffic == {result.revision_id: 100}

    response = client.call("rag-api", "/health")
    assert response.status_code == 200
    assert response.revision_id == result.revision_id


def test_canary_deploy_then_promote_to_100_then_rollback():
    client = CloudRunClient()
    v1 = client.deploy("rag-api", make_counting_app_factory([0]))
    v2 = client.deploy(
        "rag-api", make_counting_app_factory([0]), traffic_percent=20
    )
    described = client.describe_service("rag-api")
    assert described["traffic"] == {v1.revision_id: 80, v2.revision_id: 20}

    # Promote the canary to 100%.
    client.update_traffic("rag-api", {v2.revision_id: 100})
    described = client.describe_service("rag-api")
    assert described["traffic"] == {v2.revision_id: 100}

    # Something's wrong with v2 in production -- roll back.
    client.rollback("rag-api", v1.revision_id)
    described = client.describe_service("rag-api")
    assert described["traffic"] == {v1.revision_id: 100}


def test_list_revisions_returns_full_deploy_history_in_order():
    client = CloudRunClient()
    v1 = client.deploy("rag-api", make_counting_app_factory([0]))
    v2 = client.deploy(
        "rag-api", make_counting_app_factory([0]), traffic_percent=0
    )
    revisions = client.list_revisions("rag-api")
    assert [r.revision_id for r in revisions] == [v1.revision_id, v2.revision_id]


def test_bad_deploy_raises_through_the_client_and_is_still_listed():
    client = CloudRunClient()
    with pytest.raises(RevisionNotReadyError):
        client.deploy(
            "rag-api", make_counting_app_factory([0], healthy=False)
        )
    revisions = client.list_revisions("rag-api")
    assert len(revisions) == 1
    assert revisions[0].status == "failed"


def test_update_traffic_through_client_validates_sum():
    client = CloudRunClient()
    v1 = client.deploy("rag-api", make_counting_app_factory([0]))
    with pytest.raises(InvalidTrafficSplitError):
        client.update_traffic("rag-api", {v1.revision_id: 50})


def test_independent_services_do_not_share_revisions_or_traffic():
    client = CloudRunClient()
    a = client.deploy("rag-api", make_counting_app_factory([0]))
    b = client.deploy("other-service", make_counting_app_factory([0]))
    assert client.describe_service("rag-api")["traffic"] == {a.revision_id: 100}
    assert client.describe_service("other-service")["traffic"] == {b.revision_id: 100}
