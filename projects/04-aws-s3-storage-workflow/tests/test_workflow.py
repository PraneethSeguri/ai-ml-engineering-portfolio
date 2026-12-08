"""End-to-end test of the real Milestone 10 workflow: upload Project 01's
*actual* trained-model artifacts (not fixtures) to the emulated S3 bucket
over a real HTTP server, list them, retrieve them, and verify integrity.
"""
import threading
import time
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from src.s3_client import S3Client
from src.s3_emulator import create_app
from src.workflow import list_uploaded_keys, upload_artifacts

REPO_ROOT = Path(__file__).resolve().parents[3]
PROJECT_01 = REPO_ROOT / "projects" / "01-classical-ml-pipeline"


class _ServerThread(threading.Thread):
    def __init__(self, app, host="127.0.0.1", port=0):
        super().__init__(daemon=True)
        self.server = make_server(host, port, app)
        self.port = self.server.server_port

    def run(self):
        self.server.serve_forever()

    def shutdown(self):
        self.server.shutdown()


@pytest.fixture
def live_client(tmp_path):
    app = create_app(str(tmp_path / "s3-root"))
    thread = _ServerThread(app, port=0)
    thread.start()
    time.sleep(0.2)
    client = S3Client(endpoint_url=f"http://127.0.0.1:{thread.port}")
    yield client
    thread.shutdown()


@pytest.fixture
def real_project_01_artifacts():
    files = [
        PROJECT_01 / "models" / "logistic_regression.joblib",
        PROJECT_01 / "models" / "random_forest.joblib",
        PROJECT_01 / "reports" / "results.json",
    ]
    missing = [f for f in files if not f.is_file()]
    if missing:
        pytest.skip(
            f"Project 01 artifacts not found (run its pipeline first): {missing}"
        )
    return files


def test_upload_real_project_01_artifacts_and_verify_integrity(
    live_client, real_project_01_artifacts
):
    report = upload_artifacts(live_client, "ml-pipeline-artifacts", real_project_01_artifacts)

    assert len(report.uploads) == len(real_project_01_artifacts)
    assert report.all_integrity_ok
    for upload in report.uploads:
        assert upload.local_sha256 == upload.retrieved_sha256
        assert upload.size_bytes > 0


def test_uploaded_artifacts_are_listable_with_the_expected_prefix(
    live_client, real_project_01_artifacts
):
    upload_artifacts(live_client, "ml-pipeline-artifacts", real_project_01_artifacts)
    keys = list_uploaded_keys(live_client, "ml-pipeline-artifacts")
    assert len(keys) == len(real_project_01_artifacts)
    assert all(k.startswith("project-01-artifacts/") for k in keys)
    assert "project-01-artifacts/logistic_regression.joblib" in keys


def test_upload_artifacts_is_idempotent_for_bucket_creation(
    live_client, real_project_01_artifacts
):
    # Calling the workflow twice (e.g. a retried upload job) must not blow up
    # just because the bucket already exists from the first call.
    upload_artifacts(live_client, "ml-pipeline-artifacts", real_project_01_artifacts)
    report2 = upload_artifacts(live_client, "ml-pipeline-artifacts", real_project_01_artifacts)
    assert report2.all_integrity_ok


def test_upload_artifacts_detects_a_corrupted_retrieval(monkeypatch, live_client, tmp_path):
    # Prove the integrity check actually does something: feed the workflow a
    # client whose get_object returns tampered bytes and confirm it is
    # reported as a mismatch rather than silently passing.
    test_file = tmp_path / "artifact.txt"
    test_file.write_bytes(b"original content")

    real_get_object = live_client.get_object

    def tampered_get_object(Bucket, Key):
        result = real_get_object(Bucket=Bucket, Key=Key)
        import io

        result["Body"] = io.BytesIO(b"TAMPERED" + result["Body"].read())
        return result

    monkeypatch.setattr(live_client, "get_object", tampered_get_object)

    report = upload_artifacts(live_client, "tamper-test-bucket", [test_file])
    assert report.all_integrity_ok is False
    assert report.uploads[0].integrity_ok is False
