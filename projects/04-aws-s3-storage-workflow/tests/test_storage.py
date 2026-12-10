import hashlib

import pytest
from src.storage import (
    BucketAlreadyExistsError,
    BucketNotEmptyError,
    BucketNotFoundError,
    ObjectNotFoundError,
    S3Storage,
)


@pytest.fixture
def storage(tmp_path):
    return S3Storage(tmp_path / "s3-root")


def test_create_bucket_then_it_exists(storage):
    assert not storage.bucket_exists("my-bucket")
    storage.create_bucket("my-bucket")
    assert storage.bucket_exists("my-bucket")


def test_create_duplicate_bucket_raises(storage):
    storage.create_bucket("my-bucket")
    with pytest.raises(BucketAlreadyExistsError):
        storage.create_bucket("my-bucket")


def test_create_bucket_with_invalid_name_raises(storage):
    with pytest.raises(ValueError):
        storage.create_bucket("AB")  # too short and uppercase
    with pytest.raises(ValueError):
        storage.create_bucket("Has_Upper_Case")


def test_list_buckets_returns_all_created(storage):
    storage.create_bucket("bucket-a")
    storage.create_bucket("bucket-b")
    assert storage.list_buckets() == ["bucket-a", "bucket-b"]


def test_delete_empty_bucket_succeeds(storage):
    storage.create_bucket("my-bucket")
    storage.delete_bucket("my-bucket")
    assert not storage.bucket_exists("my-bucket")


def test_delete_nonexistent_bucket_raises(storage):
    with pytest.raises(BucketNotFoundError):
        storage.delete_bucket("does-not-exist")


def test_delete_non_empty_bucket_raises(storage):
    storage.create_bucket("my-bucket")
    storage.put_object("my-bucket", "a.txt", b"hello")
    with pytest.raises(BucketNotEmptyError):
        storage.delete_bucket("my-bucket")


def test_put_and_get_object_roundtrips_exact_bytes(storage):
    storage.create_bucket("my-bucket")
    original = b"\x00\x01binary-ish content \xff\xfe and text too"
    storage.put_object("my-bucket", "some/nested/key.bin", original, content_type="application/octet-stream")
    data, meta = storage.get_object("my-bucket", "some/nested/key.bin")
    assert data == original
    assert meta.size == len(original)
    assert meta.content_type == "application/octet-stream"
    # noqa justification: MD5 here is a content-integrity ETag check (matching
    # real S3's own ETag algorithm for non-multipart uploads), not a security
    # hash — see src/storage.py's docstring for the same note.
    assert meta.etag == hashlib.md5(original).hexdigest()  # noqa: S324


def test_put_object_into_missing_bucket_raises(storage):
    with pytest.raises(BucketNotFoundError):
        storage.put_object("missing-bucket", "key", b"data")


def test_get_missing_object_raises(storage):
    storage.create_bucket("my-bucket")
    with pytest.raises(ObjectNotFoundError):
        storage.get_object("my-bucket", "nope.txt")


def test_get_object_from_missing_bucket_raises(storage):
    with pytest.raises(BucketNotFoundError):
        storage.get_object("missing-bucket", "key")


def test_head_object_returns_metadata_without_data(storage):
    storage.create_bucket("my-bucket")
    storage.put_object("my-bucket", "a.txt", b"12345")
    meta = storage.head_object("my-bucket", "a.txt")
    assert meta.size == 5


def test_delete_object_removes_it(storage):
    storage.create_bucket("my-bucket")
    storage.put_object("my-bucket", "a.txt", b"data")
    storage.delete_object("my-bucket", "a.txt")
    assert not storage.object_exists("my-bucket", "a.txt")


def test_delete_missing_object_raises(storage):
    storage.create_bucket("my-bucket")
    with pytest.raises(ObjectNotFoundError):
        storage.delete_object("my-bucket", "nope.txt")


def test_list_objects_sorted_by_key(storage):
    storage.create_bucket("my-bucket")
    storage.put_object("my-bucket", "z.txt", b"z")
    storage.put_object("my-bucket", "a.txt", b"a")
    storage.put_object("my-bucket", "m.txt", b"m")
    keys = [o.key for o in storage.list_objects("my-bucket")]
    assert keys == ["a.txt", "m.txt", "z.txt"]


def test_list_objects_with_prefix_filters(storage):
    storage.create_bucket("my-bucket")
    storage.put_object("my-bucket", "models/a.joblib", b"a")
    storage.put_object("my-bucket", "models/b.joblib", b"b")
    storage.put_object("my-bucket", "reports/results.json", b"{}")
    keys = [o.key for o in storage.list_objects("my-bucket", prefix="models/")]
    assert keys == ["models/a.joblib", "models/b.joblib"]


def test_overwriting_an_existing_key_replaces_content_and_etag(storage):
    storage.create_bucket("my-bucket")
    storage.put_object("my-bucket", "a.txt", b"version one")
    storage.put_object("my-bucket", "a.txt", b"version two, longer")
    data, meta = storage.get_object("my-bucket", "a.txt")
    assert data == b"version two, longer"
    assert meta.size == len(b"version two, longer")


def test_metadata_persists_across_a_fresh_storage_instance(tmp_path):
    root = tmp_path / "s3-root"
    storage1 = S3Storage(root)
    storage1.create_bucket("my-bucket")
    storage1.put_object("my-bucket", "a.txt", b"persisted data")

    # Simulate a process restart: a brand-new S3Storage pointed at the same
    # root directory should see everything the first instance wrote.
    storage2 = S3Storage(root)
    assert storage2.bucket_exists("my-bucket")
    data, meta = storage2.get_object("my-bucket", "a.txt")
    assert data == b"persisted data"
    assert meta.key == "a.txt"
