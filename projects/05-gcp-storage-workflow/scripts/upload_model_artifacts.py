#!/usr/bin/env python3
"""Real, runnable demonstration of the Milestone 11 workflow: start the GCS
emulator as an actual HTTP server (a real socket, real requests -- not the
Flask in-process test client), upload Project 01's real model artifacts
(the two trained .joblib models plus the experiment-tracking/report files),
list them back from the "bucket", download each one, verify byte-for-byte
integrity via SHA-256, and then demonstrate GCS's real generation-increment
behavior by re-uploading one artifact a second time. Writes a JSON report to
reports/gcs_workflow_report.json.

Usage (from this project's directory):
    python3 scripts/upload_model_artifacts.py
"""
import json
import sys
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from werkzeug.serving import make_server  # noqa: E402

from src.gcs_client import GCSClient  # noqa: E402
from src.gcs_emulator import create_app  # noqa: E402
from src.workflow import list_uploaded_blob_names, upload_artifacts  # noqa: E402

REPO_ROOT = PROJECT_ROOT.parent.parent
PROJECT_01 = REPO_ROOT / "projects" / "01-classical-ml-pipeline"
BUCKET_NAME = "ml-pipeline-artifacts-gcs"


class _ServerThread(threading.Thread):
    def __init__(self, app, host="127.0.0.1", port=0):
        super().__init__(daemon=True)
        self.server = make_server(host, port, app)
        self.port = self.server.server_port

    def run(self):
        self.server.serve_forever()

    def shutdown(self):
        self.server.shutdown()


def main() -> None:
    local_files = [
        PROJECT_01 / "models" / "logistic_regression.joblib",
        PROJECT_01 / "models" / "random_forest.joblib",
        PROJECT_01 / "reports" / "results.json",
        PROJECT_01 / "reports" / "hyperparameter_search.json",
    ]
    missing = [f for f in local_files if not f.is_file()]
    if missing:
        print("Missing expected Project 01 artifact(s), aborting:")
        for f in missing:
            print(f"  - {f}")
        sys.exit(1)

    storage_root = PROJECT_ROOT / "gcs-data"
    app = create_app(str(storage_root))
    server_thread = _ServerThread(app, port=0)
    server_thread.start()
    time.sleep(0.2)  # let the socket actually come up before we hit it

    endpoint = f"http://127.0.0.1:{server_thread.port}"
    print(f"Started real GCS-emulator HTTP server at {endpoint}")

    try:
        client = GCSClient(endpoint_url=endpoint)

        print(f"Uploading {len(local_files)} real artifact(s) from {PROJECT_01} ...")
        report = upload_artifacts(client, BUCKET_NAME, local_files)

        print("\nListing blobs back from the bucket over real HTTP:")
        for name in list_uploaded_blob_names(client, BUCKET_NAME):
            print(f"  - {name}")

        print("\nIntegrity check (SHA-256 of local file vs. downloaded bytes):")
        for upload in report.uploads:
            status = "OK" if upload.integrity_ok else "MISMATCH"
            print(
                f"  [{status}] {upload.blob_name} "
                f"({upload.size_bytes} bytes, generation={upload.generation}, "
                f"md5={upload.md5_hash})"
            )

        if report.generation_check:
            gc = report.generation_check
            print(
                f"\nGeneration-increment check on {gc.blob_name!r}: "
                f"{gc.first_generation} -> {gc.second_generation} "
                f"({'OK, incremented by 1' if gc.generation_increased else 'UNEXPECTED'})"
            )

        reports_dir = PROJECT_ROOT / "reports"
        reports_dir.mkdir(exist_ok=True)
        report_path = reports_dir / "gcs_workflow_report.json"
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report.to_dict(), f, indent=2)
        print(f"\nWrote workflow report to {report_path}")

        if not report.all_integrity_ok:
            print("\nFAIL: at least one artifact failed integrity verification.")
            sys.exit(1)
        if report.generation_check and not report.generation_check.generation_increased:
            print("\nFAIL: generation did not increment as expected on overwrite.")
            sys.exit(1)
        print("\nPASS: all artifacts uploaded, listed, downloaded, verified byte-for-byte, "
              "and the generation-increment behavior was confirmed.")
    finally:
        server_thread.shutdown()


if __name__ == "__main__":
    main()
