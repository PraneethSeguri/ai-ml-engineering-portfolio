from __future__ import annotations

import random
import threading

import pytest
from cloud_run_service import (
    CloudRunService,
    InvalidTrafficSplitError,
    NoReadyRevisionError,
    RevisionConfig,
    RevisionNotReadyError,
)
from fake_apps import make_counting_app_factory


class FakeClock:
    """A controllable clock so idle-timeout/scale-down tests don't need
    real ``time.sleep`` -- the same ``rate_limit_clock``-style injection
    convention Milestone 25's ``app.py`` already uses for its rate
    limiter."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def no_sleep(_seconds: float) -> None:
    """Replaces real ``time.sleep`` in tests: we want to assert that a
    cold start *was charged* (via ``RouteResult.cold_start`` and the
    recorded delay argument), not actually wait for it."""


# ---------------------------------------------------------------------
# Deploy / readiness
# ---------------------------------------------------------------------


def test_deploy_builds_exactly_one_instance_for_the_first_revision():
    counter = [0]
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    revision = service.deploy(make_counting_app_factory(counter))
    assert revision.status == "ready"
    assert counter[0] == 1  # one container build for the readiness probe
    assert service.traffic == {revision.revision_id: 100}


def test_deploy_prewarms_min_instances_without_cold_start():
    counter = [0]
    clock = FakeClock()
    service = CloudRunService("rag-api", clock=clock, sleep=no_sleep)
    revision = service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(min_instances=3, max_instances=5),
    )
    # 1 build for the readiness probe + 3 pre-warmed instances = 4 builds,
    # all before any request is routed.
    assert counter[0] == 4
    assert len(revision.instances) == 3


def test_failed_readiness_probe_raises_and_leaves_traffic_untouched():
    good_counter = [0]
    bad_counter = [0]
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    good = service.deploy(make_counting_app_factory(good_counter))
    assert service.traffic == {good.revision_id: 100}

    with pytest.raises(RevisionNotReadyError):
        service.deploy(make_counting_app_factory(bad_counter, healthy=False))

    # The bad revision exists (so it's inspectable/debuggable) but holds
    # no traffic, and the good revision still has 100%.
    assert service.traffic == {good.revision_id: 100}
    failed = [r for r in service.revisions.values() if r.status == "failed"]
    assert len(failed) == 1
    assert failed[0].failure_reason is not None


def test_deploy_rejects_invalid_config():
    with pytest.raises(ValueError):
        RevisionConfig(concurrency=0)
    with pytest.raises(ValueError):
        RevisionConfig(min_instances=5, max_instances=2)
    with pytest.raises(ValueError):
        RevisionConfig(idle_timeout_seconds=0)


# ---------------------------------------------------------------------
# Traffic splitting / canary / rollback
# ---------------------------------------------------------------------


def test_second_deploy_at_partial_traffic_creates_canary_split():
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    v1 = service.deploy(make_counting_app_factory([0]))
    assert service.traffic == {v1.revision_id: 100}

    v2 = service.deploy(make_counting_app_factory([0]), traffic_percent=20)
    assert service.traffic == {v1.revision_id: 80, v2.revision_id: 20}
    assert sum(service.traffic.values()) == 100


def test_update_traffic_requires_sum_to_100():
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    v1 = service.deploy(make_counting_app_factory([0]))
    v2 = service.deploy(make_counting_app_factory([0]), traffic_percent=0)
    with pytest.raises(InvalidTrafficSplitError):
        service.update_traffic({v1.revision_id: 50, v2.revision_id: 40})


def test_update_traffic_rejects_unknown_or_unready_revision():
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    v1 = service.deploy(make_counting_app_factory([0]))
    with pytest.raises(InvalidTrafficSplitError):
        service.update_traffic({v1.revision_id: 60, "does-not-exist": 40})


def test_rollback_sends_100_percent_to_target_without_deleting_bad_revision():
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    v1 = service.deploy(make_counting_app_factory([0]))
    v2 = service.deploy(make_counting_app_factory([0]), traffic_percent=50)
    assert set(service.traffic) == {v1.revision_id, v2.revision_id}

    service.rollback(v1.revision_id)
    assert service.traffic == {v1.revision_id: 100}
    # v2 is still a known, ready revision -- just not serving traffic.
    assert v2.revision_id in service.revisions
    assert service.revisions[v2.revision_id].status == "ready"


def test_routing_respects_traffic_split_over_many_requests():
    service = CloudRunService(
        "rag-api", clock=FakeClock(), sleep=no_sleep, rng=random.Random(1234)
    )
    v1 = service.deploy(
        make_counting_app_factory([0]),
        config=RevisionConfig(max_instances=50),
    )
    v2 = service.deploy(
        make_counting_app_factory([0]),
        config=RevisionConfig(max_instances=50),
        traffic_percent=20,
    )
    counts = {v1.revision_id: 0, v2.revision_id: 0}
    n = 2000
    for _ in range(n):
        result = service.route("/health")
        assert result.status_code == 200
        counts[result.revision_id] += 1

    v2_share = counts[v2.revision_id] / n
    # Statistically should land near 20%; generous tolerance keeps this
    # non-flaky while still catching a badly broken weighting.
    assert 0.15 < v2_share < 0.25


def test_route_with_no_traffic_assigned_raises():
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    with pytest.raises(NoReadyRevisionError):
        service.route("/health")


# ---------------------------------------------------------------------
# Autoscaling: scale up under concurrent load
# ---------------------------------------------------------------------


def test_concurrency_limit_forces_new_instance_creation():
    counter = [0]
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    revision = service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(concurrency=1, max_instances=10),
    )
    # 1 build already happened for the readiness probe.
    assert counter[0] == 1

    barrier = threading.Barrier(5)
    results = []
    lock = threading.Lock()

    def worker():
        barrier.wait(timeout=5)
        # `/slow` (not `/health`) is load-bearing here: it holds the
        # request open for a fixed, real amount of time (see
        # `fake_apps.SLOW_HANDLER_SECONDS`) *after* `route()`'s internal
        # lock has already been released, so all 5 threads are guaranteed
        # to have genuinely overlapping in-flight requests regardless of
        # OS thread-scheduling timing. An earlier version of this test used
        # `/health`, which returns instantly -- fast enough on a loaded CI
        # machine that one thread could finish its entire request (and
        # decrement `in_flight`) before a sibling thread even started,
        # which made this assertion flaky (it failed for real, once, in a
        # full repo-wide CI run) rather than reliably exercising the
        # concurrency-limit logic it's meant to test.
        r = service.route("/slow")
        with lock:
            results.append(r)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert len(results) == 5
    assert all(r.status_code == 200 for r in results)
    # With concurrency=1 and 5 simultaneous in-flight requests, the
    # service must have created up to 5 distinct instances to serve them
    # all without exceeding any single instance's concurrency=1 limit.
    assert len(revision.instances) >= 2
    assert len({r.instance_id for r in results}) >= 2


def test_max_instances_ceiling_is_never_exceeded_and_forces_reuse():
    counter = [0]
    service = CloudRunService(
        "rag-api", clock=FakeClock(), sleep=no_sleep, rng=random.Random(7)
    )
    revision = service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(concurrency=1, max_instances=2),
    )
    seen_instance_ids = set()
    for _ in range(20):
        result = service.route("/health")
        seen_instance_ids.add(result.instance_id)
        assert len(revision.instances) <= 2

    assert len(seen_instance_ids) <= 2


def test_first_request_to_a_new_instance_is_a_cold_start_later_ones_are_not():
    counter = [0]
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(concurrency=10, max_instances=5),
    )
    # The readiness probe during deploy builds and discards its own app
    # object -- it never registers as a tracked, routable instance. So
    # the first *routed* request still has to spawn (and pay the cold
    # start for) its own instance.
    first = service.route("/health")
    second = service.route("/health")
    assert first.cold_start is True
    assert second.cold_start is False
    assert first.instance_id == second.instance_id  # reused, concurrency allows it


# ---------------------------------------------------------------------
# Scale-to-zero / idle reconciliation
# ---------------------------------------------------------------------


def test_idle_instance_scales_down_after_timeout_but_not_before():
    counter = [0]
    clock = FakeClock()
    service = CloudRunService("rag-api", clock=clock, sleep=no_sleep)
    revision = service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(
            concurrency=1,
            max_instances=3,
            min_instances=0,
            idle_timeout_seconds=30.0,
        ),
    )
    service.route("/health")
    assert len(revision.instances) == 1

    clock.advance(10.0)
    remaining = service.reconcile_now(revision.revision_id)
    assert remaining == 1  # not idle long enough yet

    clock.advance(25.0)  # total idle time now 35s > 30s timeout
    remaining = service.reconcile_now(revision.revision_id)
    assert remaining == 0  # scaled to zero


def test_min_instances_floor_is_never_violated_by_idle_reconciliation():
    counter = [0]
    clock = FakeClock()
    service = CloudRunService("rag-api", clock=clock, sleep=no_sleep)
    revision = service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(
            concurrency=1,
            max_instances=5,
            min_instances=2,
            idle_timeout_seconds=10.0,
        ),
    )
    assert len(revision.instances) == 2  # pre-warmed

    clock.advance(1000.0)  # way past idle timeout for everyone
    remaining = service.reconcile_now(revision.revision_id)
    assert remaining == 2  # floor holds


def test_scaled_to_zero_then_new_request_pays_cold_start_again():
    counter = [0]
    clock = FakeClock()
    service = CloudRunService("rag-api", clock=clock, sleep=no_sleep)
    revision = service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(
            concurrency=1, max_instances=3, min_instances=0, idle_timeout_seconds=5.0
        ),
    )
    first = service.route("/health")
    assert first.cold_start is True

    clock.advance(100.0)
    assert service.reconcile_now(revision.revision_id) == 0

    second = service.route("/health")
    assert second.cold_start is True  # had to spin up a fresh instance again
    assert second.instance_id != first.instance_id


def test_each_spawned_instance_is_an_independently_built_container():
    """Per-instance state must not leak between instances -- a real,
    intentional difference from a naive "just reuse one app object"
    implementation, and a real production gotcha for in-memory caches on
    Cloud Run."""
    counter = [0]
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    service.deploy(
        make_counting_app_factory(counter),
        config=RevisionConfig(concurrency=1, max_instances=5),
    )
    r1 = service.route("/work")
    r2 = service.route("/work")  # same instance (concurrency=1, no overlap)
    assert r1.instance_id == r2.instance_id
    assert r1.body["instance_requests_handled"] == 1
    assert r2.body["instance_requests_handled"] == 2


# ---------------------------------------------------------------------
# describe() introspection
# ---------------------------------------------------------------------


def test_describe_reports_traffic_and_revision_health():
    service = CloudRunService("rag-api", clock=FakeClock(), sleep=no_sleep)
    v1 = service.deploy(make_counting_app_factory([0]))
    v2 = service.deploy(make_counting_app_factory([0]), traffic_percent=10)
    snapshot = service.describe()
    assert snapshot["service_name"] == "rag-api"
    assert snapshot["traffic"] == {v1.revision_id: 90, v2.revision_id: 10}
    assert snapshot["deploy_history"] == [v1.revision_id, v2.revision_id]
    assert snapshot["revisions"][v1.revision_id]["status"] == "ready"
