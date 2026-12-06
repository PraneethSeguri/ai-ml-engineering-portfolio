"""
Tests for Milestone 5: experiment tracking & reproducibility.

Covers the standalone `ExperimentTracker` (SQLite-backed run log) in
isolation using a temp DB per test, plus one integration test proving
`run_pipeline` actually calls through to it on a real training run.
"""
import json

import pytest

from src import pipeline
from src.experiment_tracking import (
    ExperimentTracker,
    ExperimentTrackingError,
    get_git_commit_hash,
)

VALID_REPORT = {
    "dataset": "breast_cancer_wisconsin (sklearn built-in)",
    "n_samples": 569,
    "n_features": 32,
    "train_size": 398,
    "val_size": 57,
    "test_size": 114,
    "results": [
        {"model_name": "logistic_regression", "accuracy": 0.9825, "roc_auc": 0.9977},
        {"model_name": "random_forest", "accuracy": 0.9737, "roc_auc": 0.9931},
    ],
    "best_model": "logistic_regression",
}


def _tracker(tmp_path):
    return ExperimentTracker(
        db_path=tmp_path / "experiments.db",
        jsonl_path=tmp_path / "experiments.jsonl",
    )


def test_log_run_creates_a_queryable_row(tmp_path):
    tracker = _tracker(tmp_path)
    assert tracker.count_runs() == 0

    run = tracker.log_run(VALID_REPORT, random_state=42, params={"rf_n_estimators": 200})

    assert tracker.count_runs() == 1
    runs = tracker.get_runs()
    assert len(runs) == 1
    assert runs[0].run_id == run.run_id
    assert runs[0].best_model == "logistic_regression"
    assert runs[0].best_roc_auc == pytest.approx(0.9977)
    assert runs[0].params == {"rf_n_estimators": 200}
    assert runs[0].metrics["random_forest"]["accuracy"] == pytest.approx(0.9737)
    # git commit hash is always captured, never left blank
    assert runs[0].git_commit  # non-empty string


def test_multiple_runs_accumulate_rather_than_overwrite(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run(VALID_REPORT, random_state=1, params={"rf_n_estimators": 10})
    tracker.log_run(VALID_REPORT, random_state=2, params={"rf_n_estimators": 500})

    assert tracker.count_runs() == 2
    seeds = {r.random_state for r in tracker.get_runs()}
    assert seeds == {1, 2}
    # each run is a distinct, independently retrievable row
    run_ids = {r.run_id for r in tracker.get_runs()}
    assert len(run_ids) == 2


def test_get_best_run_ranks_by_roc_auc(tmp_path):
    tracker = _tracker(tmp_path)
    worse_report = json.loads(json.dumps(VALID_REPORT))
    worse_report["results"][0]["roc_auc"] = 0.80
    worse_report["best_model"] = "logistic_regression"

    tracker.log_run(worse_report, random_state=1)
    tracker.log_run(VALID_REPORT, random_state=2)  # roc_auc 0.9977, better

    best = tracker.get_best_run()
    assert best is not None
    assert best.random_state == 2
    assert best.best_roc_auc == pytest.approx(0.9977)


def test_get_best_run_on_empty_tracker_returns_none(tmp_path):
    tracker = _tracker(tmp_path)
    assert tracker.get_best_run() is None


def test_log_run_rejects_report_missing_required_fields(tmp_path):
    tracker = _tracker(tmp_path)
    broken = {k: v for k, v in VALID_REPORT.items() if k != "best_model"}
    with pytest.raises(ExperimentTrackingError):
        tracker.log_run(broken, random_state=42)
    assert tracker.count_runs() == 0  # the bad run must not be partially written


def test_log_run_rejects_best_model_not_present_in_results(tmp_path):
    tracker = _tracker(tmp_path)
    broken = json.loads(json.dumps(VALID_REPORT))
    broken["best_model"] = "a_model_that_does_not_exist"
    with pytest.raises(ExperimentTrackingError):
        tracker.log_run(broken, random_state=42)
    assert tracker.count_runs() == 0


def test_log_run_writes_a_jsonl_mirror_for_human_readability(tmp_path):
    tracker = _tracker(tmp_path)
    tracker.log_run(VALID_REPORT, random_state=42)

    jsonl_path = tmp_path / "experiments.jsonl"
    assert jsonl_path.exists()
    lines = jsonl_path.read_text().strip().splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["best_model"] == "logistic_regression"
    assert row["random_state"] == 42


def test_get_git_commit_hash_returns_a_real_hash_in_this_repo():
    commit = get_git_commit_hash()
    # either a real 40-char git SHA, or the documented 'unknown' fallback --
    # never empty, never an exception bubbling up
    assert commit == "unknown" or (len(commit) == 40 and all(c in "0123456789abcdef" for c in commit))


def test_run_pipeline_logs_a_real_training_run_to_the_tracker(tmp_path):
    """Integration test: the real pipeline, wired to a throwaway tracker,
    actually produces one new tracked run with metrics that match the
    report it returns -- not a mocked call, a real end-to-end run."""
    tracker = _tracker(tmp_path)
    assert tracker.count_runs() == 0

    report = pipeline.run_pipeline(random_state=7, rf_n_estimators=50, tracker=tracker)

    assert tracker.count_runs() == 1
    logged = tracker.get_runs()[0]
    assert logged.random_state == 7
    assert logged.params == {"rf_n_estimators": 50}
    assert logged.best_model == report["best_model"]
    assert logged.best_roc_auc == pytest.approx(
        next(r["roc_auc"] for r in report["results"] if r["model_name"] == report["best_model"])
    )

    # a second run with a different hyperparameter accumulates, doesn't overwrite
    pipeline.run_pipeline(random_state=7, rf_n_estimators=999, tracker=tracker)
    assert tracker.count_runs() == 2
    param_values = {r.params.get("rf_n_estimators") for r in tracker.get_runs()}
    assert param_values == {50, 999}


def test_run_pipeline_track_false_does_not_touch_the_tracker(tmp_path):
    tracker = _tracker(tmp_path)
    pipeline.run_pipeline(random_state=7, track=False, tracker=tracker)
    assert tracker.count_runs() == 0
