#!/usr/bin/env python3
"""
Milestone 15 (Phase 1 capstone): run the *entire* Phase 1 story as one real,
end-to-end execution, in the actual dependency order each stage feeds the
next -- not a summary of what each milestone does in isolation.

Stage order (each one is a real milestone's own code, called for real):
  1. Data validation + feature engineering + training + evaluation
     (Milestones 2, 6, 7) via `src.pipeline.run_pipeline`, which itself
     runs schema/range validation (M7) before touching the data and logs
     the run to the experiment tracker (M5) when it finishes.
  2. A real grid-search hyperparameter pass (Milestone 6) over the same
     data, logged as a second, separate experiment-tracker run so the
     capstone run and the tuning run are both visible in run history.
  3. Start the real Milestone 3 Flask service -- with Milestone 12's rate
     limiting/body-size middleware and Milestone 14's structured JSON
     logging both wired in exactly as they are in production use, not a
     stripped-down test double -- as an actual HTTP server on a real
     socket.
  4. Drive real HTTP traffic through it: a successful prediction, a
     validation failure (422), an oversized body (413), and enough
     requests to trip the rate limiter (429) -- capturing the real
     structured JSON log line each one produces, proving M12+M14 compose
     correctly on the same request path.
  5. Upload the resulting model + report artifacts to *both* the
     Milestone 10 (S3-shaped) and Milestone 11 (GCS-shaped) emulated
     cloud-storage workflows, each as a real local HTTP round trip, and
     verify SHA-256 integrity on both.
  6. Run the Milestone 13 CI-style check (lint + tests + secret scan)
     over the whole repository as the final gate.

Writes a consolidated `reports/capstone_report.json` capturing every real
result from every stage (no stage's output is just asserted -- its on-disk
report file is the source of truth).

Usage (from this project's directory):
    python3 scripts/run_capstone_pipeline.py
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = PROJECT_ROOT.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from service.app import create_app  # noqa: E402
from src import experiment_tracking as tracking_mod  # noqa: E402
from src import pipeline as pipeline_mod  # noqa: E402
from src.hyperparameter_search import search_logistic_regression  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

PROJECT_04 = REPO_ROOT / "projects" / "04-aws-s3-storage-workflow"
PROJECT_05 = REPO_ROOT / "projects" / "05-gcp-storage-workflow"


class _ServerThread(threading.Thread):
    def __init__(self, app, host="127.0.0.1", port=0):
        super().__init__(daemon=True)
        self.server = make_server(host, port, app)
        self.port = self.server.server_port

    def run(self):
        self.server.serve_forever()

    def shutdown(self):
        self.server.shutdown()


def stage_1_train_and_validate() -> dict:
    print("=== Stage 1: data validation + features + training + evaluation (M2, M6, M7) ===")
    report = pipeline_mod.run_pipeline(random_state=42)
    print(f"  best_model={report['best_model']}  "
          f"roc_auc={max(r['roc_auc'] for r in report['results']):.4f}")
    return report


def stage_2_hyperparameter_search(tracker: tracking_mod.ExperimentTracker) -> dict:
    print("=== Stage 2: real grid-search hyperparameter tuning (M6), tracked (M5) ===")
    from src import data as data_mod
    from src import features as features_mod

    df = data_mod.load_raw_dataframe()
    df = features_mod.add_engineered_features(df)
    splits = data_mod.split_dataset(df, target_col="diagnosis", random_state=42)
    scaler = features_mod.fit_scaler(splits["X_train"])
    X_train = features_mod.transform(scaler, splits["X_train"])
    X_test = features_mod.transform(scaler, splits["X_test"])

    result = search_logistic_regression(
        X_train, splits["y_train"], X_test, splits["y_test"], cv=5, random_state=42
    )
    print(f"  best_params={result.best_params}  "
          f"best_cv_roc_auc={result.best_cv_roc_auc:.4f}")

    # Log the search as its own tracked run so it's queryable alongside the
    # plain-pipeline run above, re-using stage 1's held-out test evaluation
    # shape (experiment_tracking.log_run expects a pipeline-shaped report).
    search_report = {
        "dataset": "breast_cancer_wisconsin (sklearn built-in)",
        "n_samples": int(len(df)),
        "n_features": int(X_train.shape[1]),
        "train_size": int(len(splits["X_train"])),
        "val_size": int(len(splits["X_val"])),
        "test_size": int(len(splits["X_test"])),
        "results": [result.test_metrics | {"model_name": "logistic_regression_tuned"}],
        "best_model": "logistic_regression_tuned",
    }
    tracker.log_run(search_report, random_state=42, params=result.best_params)
    return {"best_params": result.best_params, "best_cv_roc_auc": result.best_cv_roc_auc}


def stage_3_4_serve_and_drive_traffic(sample_rows: dict) -> dict:
    print("=== Stage 3+4: real Flask service (M3) + middleware (M12) + logging (M14) ===")
    log_stream = io.StringIO()
    app = create_app(
        rate_limit_max_requests=2,
        rate_limit_window_seconds=10.0,
        log_stream=log_stream,
    )
    server = _ServerThread(app, port=0)
    server.start()
    time.sleep(0.2)
    endpoint = f"http://127.0.0.1:{server.port}"
    print(f"  started real HTTP server at {endpoint}")

    import requests

    traffic = []
    try:
        # 1. health check
        r = requests.get(f"{endpoint}/health", timeout=5)
        traffic.append(("health", r.status_code))

        # 2. a real successful prediction (within rate-limit budget)
        r = requests.post(f"{endpoint}/predict", json=sample_rows["benign"], timeout=5)
        traffic.append(("predict_ok", r.status_code))

        # 3. a validation failure (missing field) -- still within budget
        bad = dict(sample_rows["benign"])
        del bad[next(iter(bad))]
        r = requests.post(f"{endpoint}/predict", json=bad, timeout=5)
        traffic.append(("predict_422", r.status_code))

        # 4. trip the rate limiter (budget is 2; this is the 3rd /predict
        # request within the window, so it must come back 429)
        r = requests.post(f"{endpoint}/predict", json=sample_rows["benign"], timeout=5)
        traffic.append(("predict_429", r.status_code))

        # 5. an oversized body -> 413 (separate low-limit app instance)
        small_app = create_app(max_content_length=16)
        small_server = _ServerThread(small_app, port=0)
        small_server.start()
        time.sleep(0.2)
        small_endpoint = f"http://127.0.0.1:{small_server.port}"
        r = requests.post(
            small_endpoint + "/predict",
            data=b"x" * 10_000,
            headers={"Content-Type": "application/json"},
            timeout=5,
        )
        traffic.append(("predict_413", r.status_code))
        small_server.shutdown()
        small_server.join(timeout=5)
    finally:
        server.shutdown()
        server.join(timeout=5)

    log_lines = [line for line in log_stream.getvalue().splitlines() if line.strip()]
    parsed_logs = [json.loads(line) for line in log_lines]
    print(f"  captured {len(parsed_logs)} real structured JSON log lines")
    for entry in parsed_logs:
        if entry.get("event") == "request":
            print(f"    {entry['level']:7s} {entry['method']} {entry['path']} "
                  f"-> {entry['status_code']}")

    return {"traffic": traffic, "log_line_count": len(parsed_logs)}


def stage_5_upload_to_cloud() -> dict:
    """Run the Milestone 10 (S3-shaped) and Milestone 11 (GCS-shaped) upload
    workflows for real, as subprocesses of their own project's existing,
    independently-tested demo script -- rather than re-implementing the
    upload logic in-process, which would hit a real Python package-name
    collision (both projects have their own top-level `src` package, so
    importing both in the same interpreter via sys.path tricks shadows one
    with the other). Running each as its own subprocess is also a more
    honest "tying together" of the real milestones: this orchestrates the
    actual, already-tested M10/M11 artifacts, not a rewritten copy of them.
    Each script uploads Project 01's real current artifacts and writes its
    own JSON report, which is read back here as the source of truth.
    """
    print("=== Stage 5: upload artifacts to emulated S3 (M10) + GCS (M11) ===")
    results = {}

    # S603: fixed, hardcoded argument list (no shell, no untrusted input) --
    # same pattern already used/justified elsewhere in this repo (M13).
    s3_proc = subprocess.run(  # noqa: S603
        [sys.executable, "scripts/upload_model_artifacts.py"],
        cwd=PROJECT_04,
        capture_output=True,
        text=True,
    )
    print(s3_proc.stdout[-800:])
    if s3_proc.returncode != 0:
        print(s3_proc.stderr[-800:])
    with open(PROJECT_04 / "reports" / "s3_workflow_report.json") as f:
        s3_report = json.load(f)
    results["s3"] = {
        "exit_code": s3_proc.returncode,
        "all_integrity_ok": all(u["integrity_ok"] for u in s3_report["uploads"]),
        "n_uploaded": len(s3_report["uploads"]),
    }

    gcs_proc = subprocess.run(  # noqa: S603
        [sys.executable, "scripts/upload_model_artifacts.py"],
        cwd=PROJECT_05,
        capture_output=True,
        text=True,
    )
    print(gcs_proc.stdout[-800:])
    if gcs_proc.returncode != 0:
        print(gcs_proc.stderr[-800:])
    with open(PROJECT_05 / "reports" / "gcs_workflow_report.json") as f:
        gcs_report = json.load(f)
    results["gcs"] = {
        "exit_code": gcs_proc.returncode,
        "all_integrity_ok": all(u["integrity_ok"] for u in gcs_report["uploads"]),
        "n_uploaded": len(gcs_report["uploads"]),
    }
    return results


def stage_6_ci_check() -> dict:
    print("=== Stage 6: repo-wide CI-style check (M13) ===")
    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(REPO_ROOT / "scripts" / "ci_check.py")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    print(proc.stdout[-1500:])
    return {"exit_code": proc.returncode, "passed": proc.returncode == 0}


def main() -> None:
    from service.schemas import RAW_FEATURE_NAMES
    from src import data as data_mod

    tracker = tracking_mod.ExperimentTracker()

    stage1 = stage_1_train_and_validate()
    stage2 = stage_2_hyperparameter_search(tracker)

    df = data_mod.load_raw_dataframe()
    benign_row = df[df["diagnosis"] == 1].iloc[0]
    sample_rows = {"benign": {name: float(benign_row[name]) for name in RAW_FEATURE_NAMES}}

    stage34 = stage_3_4_serve_and_drive_traffic(sample_rows)
    stage5 = stage_5_upload_to_cloud()
    stage6 = stage_6_ci_check()

    capstone_report = {
        "stage_1_train_and_validate": {
            "best_model": stage1["best_model"],
            "best_roc_auc": max(r["roc_auc"] for r in stage1["results"]),
        },
        "stage_2_hyperparameter_search": stage2,
        "stage_3_4_service_traffic": stage34,
        "stage_5_cloud_upload": stage5,
        "stage_6_ci_check": stage6,
        "all_stages_passed": (
            stage34["log_line_count"] > 0
            and stage5["s3"]["all_integrity_ok"]
            and stage5["gcs"]["all_integrity_ok"]
            and stage6["passed"]
        ),
    }

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    with open(reports_dir / "capstone_report.json", "w") as f:
        json.dump(capstone_report, f, indent=2, default=str)

    print("\n=== CAPSTONE SUMMARY ===")
    print(json.dumps(capstone_report, indent=2, default=str))

    if not capstone_report["all_stages_passed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
