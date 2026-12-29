"""Milestone 52 -- unit tests for `CapstoneRunTracker`, mirroring
`projects/01-classical-ml-pipeline/tests/test_experiment_tracking.py`'s
own structure (a fresh `tmp_path`-backed tracker per test, so these tests
never touch the real `reports/capstone_runs.db`/`.jsonl`). The wiring
tests in `test_mlops_run_logging_wiring.py` are the ones that exercise
the real default store (deliberately, the same way Project 01's own
pipeline tests do) -- this file is about the tracker's own CRUD/derivation
logic in isolation.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from capstone_run_tracker import (  # noqa: E402
    CapstoneRunTracker,
    CapstoneRunTrackingError,
    get_git_commit_hash,
)


def _tracker(tmp_path):
    return CapstoneRunTracker(
        db_path=tmp_path / "runs.db",
        jsonl_path=tmp_path / "runs.jsonl",
    )


_MINIMAL_REPORT = {"route": "chitchat", "blocked": False, "tool_ok": True}


def test_log_run_creates_a_queryable_row(tmp_path):
    tracker = _tracker(tmp_path)
    run = tracker.log_run(_MINIMAL_REPORT)

    assert tracker.count_runs() == 1
    [fetched] = tracker.get_runs()
    assert fetched.run_id == run.run_id
    assert fetched.route == "chitchat"
    assert fetched.blocked is False
    assert fetched.ok is True


def test_log_run_rejects_report_missing_required_fields(tmp_path):
    tracker = _tracker(tmp_path)
    with pytest.raises(CapstoneRunTrackingError):
        tracker.log_run({"route": "chitchat"})


def test_ok_is_derived_not_trusted_from_caller(tmp_path):
    """A caller cannot just pass `ok=True` and have it stick -- `ok` is
    always `(not blocked) and tool_ok`, computed inside `log_run`."""
    tracker = _tracker(tmp_path)

    run = tracker.log_run({"route": "research_question", "blocked": False, "tool_ok": False, "ok": True})
    assert run.ok is False  # tool_ok=False wins, regardless of the caller's "ok"


def test_blocked_turn_is_not_itself_counted_as_a_tool_failure(tmp_path):
    """A blocked turn never reaches a tool call at all -- `tool_ok`
    defaults don't matter here, but `ok` must still be `False` because
    the turn as a whole did not produce a real answer."""
    tracker = _tracker(tmp_path)
    run = tracker.log_run({"route": None, "blocked": True, "tool_ok": True, "block_reason": "matched signature"})

    assert run.blocked is True
    assert run.ok is False
    assert run.block_reason == "matched signature"


def test_multiple_runs_accumulate_rather_than_overwrite(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run({"route": "chitchat", "blocked": False, "tool_ok": True})
    tracker.log_run({"route": "calculate", "blocked": False, "tool_ok": True})
    tracker.log_run({"route": "research_question", "blocked": False, "tool_ok": False})

    assert tracker.count_runs() == 3
    routes = {r.route for r in tracker.get_runs()}
    assert routes == {"chitchat", "calculate", "research_question"}


def test_get_runs_by_route_filters_correctly(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run({"route": "calculate", "blocked": False, "tool_ok": True})
    tracker.log_run({"route": "research_question", "blocked": False, "tool_ok": True})
    tracker.log_run({"route": "calculate", "blocked": False, "tool_ok": True})

    calc_runs = tracker.get_runs_by_route("calculate")
    assert len(calc_runs) == 2
    assert all(r.route == "calculate" for r in calc_runs)


def test_error_rate_and_blocked_rate_are_none_when_no_runs_logged(tmp_path):
    tracker = _tracker(tmp_path)
    assert tracker.error_rate() is None
    assert tracker.blocked_rate() is None


def test_error_rate_and_blocked_rate_are_computed_correctly(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run({"route": "calculate", "blocked": False, "tool_ok": True})  # ok
    tracker.log_run({"route": "research_question", "blocked": False, "tool_ok": False})  # tool failure
    tracker.log_run({"route": None, "blocked": True, "tool_ok": True})  # blocked
    tracker.log_run({"route": "chitchat", "blocked": False, "tool_ok": True})  # ok

    # 2 of 4 runs are not ok (one tool failure, one blocked).
    assert tracker.error_rate() == pytest.approx(0.5)
    # 1 of 4 runs was blocked.
    assert tracker.blocked_rate() == pytest.approx(0.25)


def test_component_versions_round_trip_through_json(tmp_path):
    tracker = _tracker(tmp_path)
    versions = {"answer_generator": "v1", "decomposer_openers": "v2", "diagnosis_model": "run-abc123"}
    run = tracker.log_run(
        {"route": "research_question", "blocked": False, "tool_ok": True, "component_versions": versions}
    )

    assert run.component_versions == versions
    [fetched] = tracker.get_runs()
    assert fetched.component_versions == versions


def test_log_run_writes_a_jsonl_mirror_for_human_readability(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run(_MINIMAL_REPORT)
    tracker.log_run(_MINIMAL_REPORT)

    jsonl_path = tmp_path / "runs.jsonl"
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2


def test_summary_rolls_up_total_and_per_route_counts(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 10.0})
    tracker.log_run({"route": "calculate", "blocked": False, "tool_ok": True, "latency_ms": 20.0})
    tracker.log_run({"route": "chitchat", "blocked": False, "tool_ok": True, "latency_ms": 5.0})

    summary = tracker.summary()
    assert summary["total_runs"] == 3
    assert summary["runs_by_route"] == {"calculate": 2, "chitchat": 1}
    assert summary["avg_latency_ms"] == pytest.approx((10.0 + 20.0 + 5.0) / 3)


def test_every_logged_run_carries_a_real_git_commit_hash(tmp_path):
    """This repo is always a real git checkout in CI/dev, so a fresh run
    should resolve to a real 40-character hash, not the 'unknown'
    fallback -- the same expectation Milestone 5's own git-commit test
    for `ExperimentTracker` makes."""
    tracker = _tracker(tmp_path)
    run = tracker.log_run(_MINIMAL_REPORT)

    assert run.git_commit != "unknown"
    assert len(run.git_commit) == 40


def test_get_git_commit_hash_never_raises_outside_a_repo(tmp_path):
    # A directory with no .git ancestor reachable within git's search --
    # `tmp_path` itself, which is not inside this repo's working tree.
    commit = get_git_commit_hash(cwd=tmp_path)
    assert isinstance(commit, str)
