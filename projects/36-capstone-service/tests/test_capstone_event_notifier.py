"""Milestone 54 (GCP half) -- unit tests for `capstone_event_notifier.py`
in isolation, the same discipline `test_capstone_artifact_storage.py` uses
for the AWS half. Every test here uses a `tmp_path`-backed metrics file,
never the real default `reports/capstone_cloud_metrics.json` (see
`test_cloud_integration_wiring.py` for tests that exercise the real
default via `CapstoneGraphDeps`/`record_run_node`).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from capstone_event_notifier import CapstoneEventNotifier  # noqa: E402


@pytest.fixture
def notifier(tmp_path) -> CapstoneEventNotifier:
    return CapstoneEventNotifier(metrics_path=tmp_path / "cloud_metrics.json")


def test_a_single_clean_turn_is_reflected_in_the_persisted_metrics_file(tmp_path, notifier):
    notifier.notify_turn({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 12.5})

    on_disk = json.loads((tmp_path / "cloud_metrics.json").read_text())
    assert on_disk["total_events"] == 1
    assert on_disk["blocked_count"] == 0
    assert on_disk["tool_failure_count"] == 0
    assert on_disk["runs_by_route"] == {"calculate": 1}
    assert on_disk["avg_latency_ms"] == pytest.approx(12.5)


def test_a_blocked_turn_increments_blocked_count_but_not_diagnosis_served(notifier):
    notifier.notify_turn(
        {"route": None, "blocked": True, "tool_ok": True, "block_reason": "injection", "latency_ms": 1.0}
    )

    assert notifier.metrics.total_events == 1
    assert notifier.metrics.blocked_count == 1
    assert notifier.metrics.diagnosis_served_count == 0
    # `route` is None for a blocked turn (never reaches `route_node`) --
    # must not be counted in `runs_by_route`.
    assert notifier.metrics.runs_by_route == {}


def test_a_failed_tool_call_increments_tool_failure_count(notifier):
    notifier.notify_turn(
        {"route": "research_question", "blocked": False, "tool_ok": False, "latency_ms": 3.0}
    )

    assert notifier.metrics.tool_failure_count == 1
    assert notifier.metrics.diagnosis_served_count == 0


def test_a_successful_diagnosis_turn_increments_diagnosis_served_count(notifier):
    notifier.notify_turn(
        {"route": "diagnosis_request", "blocked": False, "tool_ok": True, "latency_ms": 5.0}
    )

    assert notifier.metrics.diagnosis_served_count == 1
    assert notifier.metrics.runs_by_route == {"diagnosis_request": 1}


def test_a_failed_diagnosis_turn_does_not_count_as_served(notifier):
    notifier.notify_turn(
        {"route": "diagnosis_request", "blocked": False, "tool_ok": False, "latency_ms": 2.0}
    )

    assert notifier.metrics.diagnosis_served_count == 0
    assert notifier.metrics.tool_failure_count == 1


def test_average_latency_is_computed_across_multiple_turns(notifier):
    notifier.notify_turn({"route": "chitchat", "blocked": False, "tool_ok": True, "latency_ms": 10.0})
    notifier.notify_turn({"route": "chitchat", "blocked": False, "tool_ok": True, "latency_ms": 20.0})

    assert notifier.metrics.total_events == 2
    assert notifier.metrics.runs_by_route == {"chitchat": 2}
    assert notifier.metrics.to_dict()["avg_latency_ms"] == pytest.approx(15.0)


def test_metrics_survive_a_fresh_process_by_reloading_from_the_persisted_file(tmp_path):
    metrics_path = tmp_path / "cloud_metrics.json"
    first_process = CapstoneEventNotifier(metrics_path=metrics_path)
    first_process.notify_turn({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 1.0})

    second_process = CapstoneEventNotifier(metrics_path=metrics_path)

    assert second_process.metrics.total_events == 1
    assert second_process.metrics.runs_by_route == {"calculate": 1}

    second_process.notify_turn({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 3.0})
    assert second_process.metrics.total_events == 2
    # Proves the reload didn't just read total_events but reconstructed a
    # real running average (and not, e.g., overwritten it from scratch).
    assert second_process.metrics.to_dict()["avg_latency_ms"] == pytest.approx(2.0)


def test_a_malformed_existing_metrics_file_is_recovered_from_not_crashed_on(tmp_path):
    metrics_path = tmp_path / "cloud_metrics.json"
    metrics_path.write_text("{not valid json")

    notifier = CapstoneEventNotifier(metrics_path=metrics_path)

    assert notifier.metrics.total_events == 0
    # And it still works normally from here.
    notifier.notify_turn({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 1.0})
    assert notifier.metrics.total_events == 1


def test_the_underlying_pubsub_message_is_acked_after_a_successful_invocation(notifier):
    notifier.notify_turn({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 1.0})

    # A successfully-processed message leaves nothing outstanding and
    # nothing left in the backlog -- it was acked, not merely pulled.
    assert notifier._subscription.outstanding_count() == 0
    assert notifier._subscription.backlog_size() == 0
