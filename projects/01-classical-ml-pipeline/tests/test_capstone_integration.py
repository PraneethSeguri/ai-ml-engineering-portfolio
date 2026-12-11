"""
Milestone 15 (Phase 1 capstone) — real integration tests proving the
individual milestones (3, 5, 6, 7, 10, 11, 12, 14) actually compose
correctly with each other, not just that each one passes in isolation.

Every prior milestone's own test file (test_service.py, test_middleware.py,
test_logging.py, test_s3_*.py in project 04, test_gcs_*.py in project 05,
...) already proves each *piece* works on its own. What none of them prove
is that the pieces still behave correctly when actually wired together in
the order a real deployment would use them: validated data feeding a
tracked training run, that run's model served behind rate-limiting +
structured-logging middleware, and that service's own artifacts flowing
into the emulated cloud-storage workflows from Milestones 10/11. These
tests exercise exactly those seams, in-process where possible (fast) and as
real subprocesses where a genuine package boundary (two sibling projects
each with their own top-level ``src`` package) makes that the only correct
way to run both real toolchains side by side.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from service.app import create_app
from service.schemas import RAW_FEATURE_NAMES
from src import data as data_mod
from src import experiment_tracking as tracking_mod
from src import pipeline as pipeline_mod

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = PROJECT_ROOT.parent.parent
PROJECT_04 = REPO_ROOT / "projects" / "04-aws-s3-storage-workflow"
PROJECT_05 = REPO_ROOT / "projects" / "05-gcp-storage-workflow"


@pytest.fixture(scope="module")
def trained_report():
    """A real pipeline run: M7 validation -> M2 training -> M5 tracking."""
    return pipeline_mod.run_pipeline(random_state=42)


def test_validated_training_run_is_both_saved_and_tracked(trained_report, tmp_path):
    """M7 (validation) + M2 (training) + M5 (experiment tracking) together:
    a real run must produce a loadable model file on disk *and* a matching,
    queryable row in the experiment tracker -- not just one of the two."""
    model_path = PROJECT_ROOT / "models" / f"{trained_report['best_model']}.joblib"
    assert model_path.is_file()

    tracker = tracking_mod.ExperimentTracker(
        db_path=tmp_path / "experiments.db", jsonl_path=tmp_path / "experiments.jsonl"
    )
    run = tracker.log_run(trained_report, random_state=42)
    assert run.best_model == trained_report["best_model"]
    assert run.best_roc_auc == pytest.approx(
        max(r["roc_auc"] for r in trained_report["results"])
    )

    runs = tracker.get_runs()
    assert len(runs) == 1
    assert runs[0].run_id == run.run_id


def test_full_request_lifecycle_composes_middleware_and_structured_logging(
    trained_report,
):
    """M3 (serving) + M12 (rate limiting / body-size middleware) + M14
    (structured JSON logging) on the *same* request path: a tight 2-request
    rate-limit budget must still let a valid prediction succeed, reject a
    422 validation failure and a 429 throttle correctly, and every one of
    those outcomes must show up as a real, correctly-leveled parsed-JSON log
    line -- proving the three milestones don't quietly interfere with each
    other when composed (e.g. a 422 response short-circuiting before the
    rate limiter decrements, or the logger double-handling requests)."""
    import io

    log_stream = io.StringIO()
    app = create_app(
        rate_limit_max_requests=2,
        rate_limit_window_seconds=10.0,
        log_stream=log_stream,
    )
    app.config.update(TESTING=True)

    df = data_mod.load_raw_dataframe()
    benign_row = df[df["diagnosis"] == 1].iloc[0]
    valid_payload = {name: float(benign_row[name]) for name in RAW_FEATURE_NAMES}
    invalid_payload = dict(valid_payload)
    del invalid_payload[next(iter(invalid_payload))]

    with app.test_client() as client:
        r1 = client.post("/predict", json=valid_payload)
        r2 = client.post("/predict", json=invalid_payload)
        r3 = client.post("/predict", json=valid_payload)  # budget exhausted -> 429

    assert r1.status_code == 200
    assert r2.status_code == 422
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers

    log_lines = [
        json.loads(line) for line in log_stream.getvalue().splitlines() if line.strip()
    ]
    request_logs = [line for line in log_lines if line.get("event") == "request"]
    assert [entry["status_code"] for entry in request_logs] == [200, 422, 429]
    assert [entry["level"] for entry in request_logs] == ["INFO", "WARNING", "WARNING"]
    # request IDs must be distinct per request even though they share a process
    assert len({entry["request_id"] for entry in request_logs}) == 3


def test_cross_project_artifact_upload_round_trips_through_s3_and_gcs(trained_report):
    """M10 (S3-shaped emulator) + M11 (GCS-shaped emulator): the *same*
    real artifacts this project just produced (trained_report fixture)
    must round-trip, byte-for-byte, through both independently-built cloud
    -storage workflows. Run as real subprocesses of each project's own
    already-tested demo script (not reimplemented here) because projects
    04 and 05 each define their own top-level ``src`` package -- importing
    both into one interpreter via sys.path would silently shadow one with
    the other, which is itself a real, worth-knowing packaging pitfall,
    not just a test-authoring inconvenience."""
    for project_dir, report_name in (
        (PROJECT_04, "s3_workflow_report.json"),
        (PROJECT_05, "gcs_workflow_report.json"),
    ):
        proc = subprocess.run(  # noqa: S603
            [sys.executable, "scripts/upload_model_artifacts.py"],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr

        with open(project_dir / "reports" / report_name) as f:
            report = json.load(f)
        assert report["uploads"], "expected at least one uploaded artifact"
        assert all(upload["integrity_ok"] for upload in report["uploads"])
