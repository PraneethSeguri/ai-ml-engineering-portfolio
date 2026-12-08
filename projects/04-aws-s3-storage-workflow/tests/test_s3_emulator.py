import pytest

from src.s3_emulator import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "s3-root"))
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_create_bucket_returns_200(client):
    resp = client.put("/my-bucket")
    assert resp.status_code == 200
    assert resp.get_json()["created"] is True


def test_create_duplicate_bucket_returns_409(client):
    client.put("/my-bucket")
    resp = client.put("/my-bucket")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == "BucketAlreadyExists"


def test_head_bucket_existing_and_missing(client):
    client.put("/my-bucket")
    assert client.head("/my-bucket").status_code == 200
    assert client.head("/does-not-exist").status_code == 404


def test_list_buckets(client):
    client.put("/bucket-a")
    client.put("/bucket-b")
    resp = client.get("/buckets")
    assert sorted(resp.get_json()["buckets"]) == ["bucket-a", "bucket-b"]


def test_put_and_get_object_roundtrip(client):
    client.put("/my-bucket")
    put_resp = client.put(
        "/my-bucket/path/to/file.txt",
        data=b"hello world",
        content_type="text/plain",
    )
    assert put_resp.status_code == 200
    assert "etag" in put_resp.get_json()

    get_resp = client.get("/my-bucket/path/to/file.txt")
    assert get_resp.status_code == 200
    assert get_resp.data == b"hello world"
    assert get_resp.headers["Content-Type"].startswith("text/plain")
    assert get_resp.headers["ETag"] == put_resp.get_json()["etag"]


def test_put_object_into_missing_bucket_returns_404(client):
    resp = client.put("/missing-bucket/key.txt", data=b"data")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "NoSuchBucket"


def test_get_missing_object_returns_404(client):
    client.put("/my-bucket")
    resp = client.get("/my-bucket/nope.txt")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "NoSuchKey"


def test_get_object_from_missing_bucket_returns_404(client):
    resp = client.get("/missing-bucket/key.txt")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "NoSuchBucket"


def test_head_object(client):
    client.put("/my-bucket")
    client.put("/my-bucket/a.txt", data=b"12345")
    resp = client.head("/my-bucket/a.txt")
    assert resp.status_code == 200
    assert resp.headers["Content-Length"] == "5"
    assert client.head("/my-bucket/nope.txt").status_code == 404


def test_list_objects_with_prefix(client):
    client.put("/my-bucket")
    client.put("/my-bucket/models/a.joblib", data=b"a")
    client.put("/my-bucket/models/b.joblib", data=b"b")
    client.put("/my-bucket/reports/results.json", data=b"{}")

    resp = client.get("/my-bucket?prefix=models/")
    keys = [o["key"] for o in resp.get_json()["objects"]]
    assert keys == ["models/a.joblib", "models/b.joblib"]

    resp_all = client.get("/my-bucket")
    assert len(resp_all.get_json()["objects"]) == 3


def test_delete_object(client):
    client.put("/my-bucket")
    client.put("/my-bucket/a.txt", data=b"data")
    del_resp = client.delete("/my-bucket/a.txt")
    assert del_resp.status_code == 200
    assert client.get("/my-bucket/a.txt").status_code == 404


def test_delete_missing_object_returns_404(client):
    client.put("/my-bucket")
    resp = client.delete("/my-bucket/nope.txt")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "NoSuchKey"


def test_delete_empty_bucket_succeeds(client):
    client.put("/my-bucket")
    resp = client.delete("/my-bucket")
    assert resp.status_code == 200
    assert client.head("/my-bucket").status_code == 404


def test_delete_non_empty_bucket_returns_409(client):
    client.put("/my-bucket")
    client.put("/my-bucket/a.txt", data=b"data")
    resp = client.delete("/my-bucket")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == "BucketNotEmpty"


def test_delete_missing_bucket_returns_404(client):
    resp = client.delete("/does-not-exist")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "NoSuchBucket"


def test_binary_content_roundtrips_exactly(client):
    client.put("/my-bucket")
    original = bytes(range(256))  # every possible byte value
    client.put("/my-bucket/binary.bin", data=original, content_type="application/octet-stream")
    resp = client.get("/my-bucket/binary.bin")
    assert resp.data == original
