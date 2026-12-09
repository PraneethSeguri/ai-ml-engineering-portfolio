import pytest

from src.gcs_emulator import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "gcs-root"))
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_create_bucket_returns_200(client):
    resp = client.put("/storage/v1/b/my-bucket")
    assert resp.status_code == 200
    assert resp.get_json()["name"] == "my-bucket"


def test_create_duplicate_bucket_returns_409(client):
    client.put("/storage/v1/b/my-bucket")
    resp = client.put("/storage/v1/b/my-bucket")
    assert resp.status_code == 409


def test_head_bucket_existing_and_missing(client):
    client.put("/storage/v1/b/my-bucket")
    assert client.head("/storage/v1/b/my-bucket").status_code == 200
    assert client.head("/storage/v1/b/does-not-exist").status_code == 404


def test_list_buckets(client):
    client.put("/storage/v1/b/bucket-a")
    client.put("/storage/v1/b/bucket-b")
    resp = client.get("/storage/v1/b")
    assert sorted(resp.get_json()["items"]) == ["bucket-a", "bucket-b"]


def test_upload_and_download_blob_roundtrip(client):
    client.put("/storage/v1/b/my-bucket")
    upload_resp = client.post(
        "/upload/storage/v1/b/my-bucket/o?name=path/to/file.txt",
        data=b"hello world",
        content_type="text/plain",
    )
    assert upload_resp.status_code == 200
    body = upload_resp.get_json()
    assert body["generation"] == 1
    assert "md5_hash" in body

    media_resp = client.get("/storage/v1/b/my-bucket/o/path/to/file.txt?alt=media")
    assert media_resp.status_code == 200
    assert media_resp.data == b"hello world"
    assert media_resp.headers["Content-Type"].startswith("text/plain")
    assert "md5=" in media_resp.headers["X-Goog-Hash"]

    meta_resp = client.get("/storage/v1/b/my-bucket/o/path/to/file.txt")
    assert meta_resp.status_code == 200
    assert meta_resp.get_json()["md5_hash"] == body["md5_hash"]


def test_upload_without_name_param_returns_400(client):
    client.put("/storage/v1/b/my-bucket")
    resp = client.post("/upload/storage/v1/b/my-bucket/o", data=b"data")
    assert resp.status_code == 400


def test_upload_blob_into_missing_bucket_returns_404(client):
    resp = client.post(
        "/upload/storage/v1/b/missing-bucket/o?name=name.txt", data=b"data"
    )
    assert resp.status_code == 404


def test_download_missing_blob_returns_404(client):
    client.put("/storage/v1/b/my-bucket")
    resp = client.get("/storage/v1/b/my-bucket/o/nope.txt?alt=media")
    assert resp.status_code == 404


def test_get_metadata_from_missing_bucket_returns_404(client):
    resp = client.get("/storage/v1/b/missing-bucket/o/name.txt")
    assert resp.status_code == 404


def test_list_blobs_with_prefix(client):
    client.put("/storage/v1/b/my-bucket")
    client.post("/upload/storage/v1/b/my-bucket/o?name=models/a.joblib", data=b"a")
    client.post("/upload/storage/v1/b/my-bucket/o?name=models/b.joblib", data=b"b")
    client.post("/upload/storage/v1/b/my-bucket/o?name=reports/results.json", data=b"{}")

    resp = client.get("/storage/v1/b/my-bucket/o?prefix=models/")
    names = [item["name"] for item in resp.get_json()["items"]]
    assert names == ["models/a.joblib", "models/b.joblib"]

    resp_all = client.get("/storage/v1/b/my-bucket/o")
    assert len(resp_all.get_json()["items"]) == 3


def test_delete_blob(client):
    client.put("/storage/v1/b/my-bucket")
    client.post("/upload/storage/v1/b/my-bucket/o?name=a.txt", data=b"data")
    del_resp = client.delete("/storage/v1/b/my-bucket/o/a.txt")
    assert del_resp.status_code == 200
    assert client.get("/storage/v1/b/my-bucket/o/a.txt?alt=media").status_code == 404


def test_delete_missing_blob_returns_404(client):
    client.put("/storage/v1/b/my-bucket")
    resp = client.delete("/storage/v1/b/my-bucket/o/nope.txt")
    assert resp.status_code == 404


def test_delete_empty_bucket_succeeds(client):
    client.put("/storage/v1/b/my-bucket")
    resp = client.delete("/storage/v1/b/my-bucket")
    assert resp.status_code == 200
    assert client.head("/storage/v1/b/my-bucket").status_code == 404


def test_delete_non_empty_bucket_returns_409(client):
    client.put("/storage/v1/b/my-bucket")
    client.post("/upload/storage/v1/b/my-bucket/o?name=a.txt", data=b"data")
    resp = client.delete("/storage/v1/b/my-bucket")
    assert resp.status_code == 409


def test_delete_missing_bucket_returns_404(client):
    resp = client.delete("/storage/v1/b/does-not-exist")
    assert resp.status_code == 404


def test_binary_content_roundtrips_exactly(client):
    client.put("/storage/v1/b/my-bucket")
    original = bytes(range(256))  # every possible byte value
    client.post(
        "/upload/storage/v1/b/my-bucket/o?name=binary.bin",
        data=original,
        content_type="application/octet-stream",
    )
    resp = client.get("/storage/v1/b/my-bucket/o/binary.bin?alt=media")
    assert resp.data == original


def test_reuploading_same_name_increments_generation_over_http(client):
    client.put("/storage/v1/b/my-bucket")
    r1 = client.post("/upload/storage/v1/b/my-bucket/o?name=a.txt", data=b"v1")
    r2 = client.post("/upload/storage/v1/b/my-bucket/o?name=a.txt", data=b"v2, different length")
    assert r2.get_json()["generation"] == r1.get_json()["generation"] + 1
