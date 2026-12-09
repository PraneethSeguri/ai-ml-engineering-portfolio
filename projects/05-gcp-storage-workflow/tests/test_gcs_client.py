"""Integration tests for GCSClient against a *real* HTTP server (a real
socket, real TCP requests via the `requests` library) -- not the Flask
in-process test client, which test_gcs_emulator.py already covers. Same
discipline as Milestone 10's test_s3_client.py: prove the thing works over
an actual network connection, not just inside a test harness.
"""
import threading
import time

import pytest
from werkzeug.serving import make_server

from src.gcs_client import GCSClient, NotFound
from src.gcs_emulator import create_app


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
def live_server(tmp_path):
    app = create_app(str(tmp_path / "gcs-root"))
    thread = _ServerThread(app, port=0)
    thread.start()
    time.sleep(0.2)
    yield f"http://127.0.0.1:{thread.port}"
    thread.shutdown()


@pytest.fixture
def client(live_server):
    return GCSClient(endpoint_url=live_server)


def test_create_bucket_over_real_http(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    assert "my-bucket" in client.list_buckets()


def test_bucket_exists_false_for_missing_bucket(client):
    bucket = client.bucket("does-not-exist")
    assert not bucket.exists()


def test_upload_and_download_blob_roundtrip_over_real_http(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    original = b"some real bytes, including \x00 nulls and \xff high bytes"

    blob = bucket.blob("a/b/c.bin")
    blob.upload_from_string(original)
    assert blob.md5_hash is not None
    assert blob.generation == 1

    download_blob = bucket.blob("a/b/c.bin")
    data = download_blob.download_as_bytes()
    assert data == original


def test_download_missing_blob_raises_notfound(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    blob = bucket.blob("nope.txt")
    with pytest.raises(NotFound):
        blob.download_as_bytes()


def test_list_blobs_with_prefix(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    bucket.blob("models/a.joblib").upload_from_string(b"a")
    bucket.blob("models/b.joblib").upload_from_string(b"b")
    bucket.blob("reports/r.json").upload_from_string(b"{}")

    names = sorted(b.name for b in bucket.list_blobs(prefix="models/"))
    assert names == ["models/a.joblib", "models/b.joblib"]


def test_delete_blob_then_it_is_gone(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    blob = bucket.blob("a.txt")
    blob.upload_from_string(b"data")
    blob.delete()
    with pytest.raises(NotFound):
        bucket.blob("a.txt").download_as_bytes()


def test_blob_exists_true_after_upload_false_before(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    blob = bucket.blob("a.txt")
    assert not blob.exists()
    blob.upload_from_string(b"data")
    assert blob.exists()


def test_create_duplicate_bucket_raises_conflict(client):
    from src.gcs_client import Conflict

    bucket = client.bucket("my-bucket")
    bucket.create()
    with pytest.raises(Conflict):
        client.bucket("my-bucket").create()


def test_reupload_increments_generation_over_real_http(client):
    bucket = client.bucket("my-bucket")
    bucket.create()
    blob1 = bucket.blob("a.txt")
    blob1.upload_from_string(b"version 1")
    blob2 = bucket.blob("a.txt")
    blob2.upload_from_string(b"version 2, different content")
    assert blob2.generation == blob1.generation + 1


def test_upload_from_filename_and_download_to_filename(client, tmp_path):
    bucket = client.bucket("my-bucket")
    bucket.create()
    src_file = tmp_path / "source.txt"
    src_file.write_bytes(b"file-based upload content")

    blob = bucket.blob("uploaded.txt")
    blob.upload_from_filename(str(src_file))

    dest_file = tmp_path / "dest.txt"
    bucket.blob("uploaded.txt").download_to_filename(str(dest_file))
    assert dest_file.read_bytes() == b"file-based upload content"
