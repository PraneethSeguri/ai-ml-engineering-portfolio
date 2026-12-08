"""Integration tests for S3Client against a *real* HTTP server (a real
socket, real TCP requests via the `requests` library) -- not the Flask
in-process test client, which test_s3_emulator.py already covers. This is
the same discipline Milestone 4's Docker smoke test used: prove the thing
works over an actual network connection, not just inside a test harness.
"""
import threading
import time

import pytest
from werkzeug.serving import make_server

from src.s3_client import S3Client, S3ClientError
from src.s3_emulator import create_app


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
    app = create_app(str(tmp_path / "s3-root"))
    thread = _ServerThread(app, port=0)
    thread.start()
    time.sleep(0.2)
    yield f"http://127.0.0.1:{thread.port}"
    thread.shutdown()


@pytest.fixture
def client(live_server):
    return S3Client(endpoint_url=live_server)


def test_create_bucket_over_real_http(client):
    client.create_bucket(Bucket="my-bucket")
    buckets = [b["Name"] for b in client.list_buckets()["Buckets"]]
    assert "my-bucket" in buckets


def test_head_bucket_raises_for_missing_bucket(client):
    with pytest.raises(S3ClientError) as exc_info:
        client.head_bucket(Bucket="does-not-exist")
    assert exc_info.value.error_code == "NoSuchBucket"


def test_put_and_get_object_roundtrip_over_real_http(client):
    client.create_bucket(Bucket="my-bucket")
    original = b"some real bytes, including \x00 nulls and \xff high bytes"
    put_result = client.put_object(Bucket="my-bucket", Key="a/b/c.bin", Body=original)
    assert "ETag" in put_result

    result = client.get_object(Bucket="my-bucket", Key="a/b/c.bin")
    assert result["Body"].read() == original
    assert result["ETag"] == put_result["ETag"]


def test_get_object_missing_key_raises_nosuchkey(client):
    client.create_bucket(Bucket="my-bucket")
    with pytest.raises(S3ClientError) as exc_info:
        client.get_object(Bucket="my-bucket", Key="nope.txt")
    assert exc_info.value.error_code == "NoSuchKey"
    assert exc_info.value.status_code == 404


def test_list_objects_v2_with_prefix(client):
    client.create_bucket(Bucket="my-bucket")
    client.put_object(Bucket="my-bucket", Key="models/a.joblib", Body=b"a")
    client.put_object(Bucket="my-bucket", Key="models/b.joblib", Body=b"b")
    client.put_object(Bucket="my-bucket", Key="reports/r.json", Body=b"{}")

    listing = client.list_objects_v2(Bucket="my-bucket", Prefix="models/")
    keys = sorted(obj["Key"] for obj in listing["Contents"])
    assert keys == ["models/a.joblib", "models/b.joblib"]
    assert listing["KeyCount"] == 2


def test_delete_object_then_it_is_gone(client):
    client.create_bucket(Bucket="my-bucket")
    client.put_object(Bucket="my-bucket", Key="a.txt", Body=b"data")
    client.delete_object(Bucket="my-bucket", Key="a.txt")
    with pytest.raises(S3ClientError):
        client.get_object(Bucket="my-bucket", Key="a.txt")


def test_head_object_raises_nosuchkey_for_missing_key(client):
    client.create_bucket(Bucket="my-bucket")
    with pytest.raises(S3ClientError) as exc_info:
        client.head_object(Bucket="my-bucket", Key="nope.txt")
    assert exc_info.value.error_code == "NoSuchKey"


def test_create_duplicate_bucket_raises_bucketalreadyexists(client):
    client.create_bucket(Bucket="my-bucket")
    with pytest.raises(S3ClientError) as exc_info:
        client.create_bucket(Bucket="my-bucket")
    assert exc_info.value.error_code == "BucketAlreadyExists"
