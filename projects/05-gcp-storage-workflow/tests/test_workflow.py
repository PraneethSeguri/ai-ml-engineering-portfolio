"""End-to-end test of the real Milestone 11 workflow: upload Project 01's
*actual* trained-model artifacts (not fixtures) to the emulated GCS bucket
over a real HTTP server, list them, download them, verify integrity, and
confirm the generation-increment behavior.
"""
import threading
import time
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from src.gcs_client import GCSClient
from src.gcs_emulator import create_app
from src.workflow import list_uploaded_blob_names, upload_artifacts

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
    app = create_app(str(tmp_path / "gcs-root"))
    thread = _ServerThread(app, port=0)
    thread.start()
    time.sleep(0.2)
    client = GCSClient(endpoint_url=f"http://127.0.0.1:{thread.port}")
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
    report = upload_artifacts(live_client, "ml-pipeline-artifacts-gcs", real_project_01_artifacts)

    assert len(report.uploads) == len(real_project_01_artifacts)
    assert report.all_integrity_ok
    for upload in report.uploads:
        assert upload.local_sha256 == upload.retrieved_sha256
        assert upload.size_bytes > 0
        assert upload.generation == 1  # first upload of each name


def test_uploaded_artifacts_are_listable_with_the_expected_prefix(
    live_client, real_project_01_artifacts
):
    upload_artifacts(live_client, "ml-pipeline-artifacts-gcs", real_project_01_artifacts)
    names = list_uploaded_blob_names(live_client, "ml-pipeline-artifacts-gcs")
    assert len(names) == len(real_project_01_artifacts)
    assert all(n.startswith("project-01-artifacts/") for n in names)
    assert "project-01-artifacts/logistic_regression.joblib" in names


def test_upload_artifacts_is_idempotent_for_bucket_creation(
    live_client, real_project_01_artifacts
):
    # Calling the workflow twice (e.g. a retried upload job) must not blow up
    # just because the bucket already exists from the first call.
    upload_artifacts(live_client, "ml-pipeline-artifacts-gcs", real_project_01_artifacts)
    report2 = upload_artifacts(live_client, "ml-pipeline-artifacts-gcs", real_project_01_artifacts)
    assert report2.all_integrity_ok


def test_workflow_generation_check_proves_the_counter_increments(
    live_client, real_project_01_artifacts
):
    report = upload_artifacts(live_client, "ml-pipeline-artifacts-gcs", real_project_01_artifacts)
    assert report.generation_check is not None
    gc = report.generation_check
    assert gc.generation_increased is True
    assert gc.second_generation == gc.first_generation + 1


def test_upload_artifacts_detects_a_corrupted_download(monkeypatch, live_client, tmp_path):
    # Prove the integrity check actually does something: feed the workflow a
    # client whose blob download returns tampered bytes and confirm it is
    # reported as a mismatch rather than silently passing.
    test_file = tmp_path / "artifact.txt"
    test_file.write_bytes(b"original content")

    from src import gcs_client as gcs_client_module

    real_download_as_bytes = gcs_client_module.Blob.download_as_bytes

    def tampered_download_as_bytes(self):
        return b"TAMPERED" + real_download_as_bytes(self)

    monkeypatch.setattr(
        gcs_client_module.Blob, "download_as_bytes", tampered_download_as_bytes
    )

    report = upload_artifacts(live_client, "tamper-test-bucket", [test_file])
    assert report.all_integrity_ok is False
    assert report.uploads[0].integrity_ok is False
