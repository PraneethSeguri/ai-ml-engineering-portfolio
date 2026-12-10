import base64
import hashlib

import pytest
from src.gcs_storage import (
    BlobNotFoundError,
    BucketAlreadyExistsError,
    BucketNotEmptyError,
    BucketNotFoundError,
    GCSStorage,
)


@pytest.fixture
def storage(tmp_path):
    return GCSStorage(tmp_path / "gcs-root")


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
        storage.create_bucket("Has_Upper_Case!")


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
    storage.upload_blob("my-bucket", "a.txt", b"hello")
    with pytest.raises(BucketNotEmptyError):
        storage.delete_bucket("my-bucket")


def test_upload_and_download_blob_roundtrips_exact_bytes(storage):
    storage.create_bucket("my-bucket")
    original = b"\x00\x01binary-ish content \xff\xfe and text too"
    storage.upload_blob(
        "my-bucket", "some/nested/name.bin", original, content_type="application/octet-stream"
    )
    data, meta = storage.download_blob("my-bucket", "some/nested/name.bin")
    assert data == original
    assert meta.size == len(original)
    assert meta.content_type == "application/octet-stream"
    # noqa justification: MD5 here is GCS's real content-integrity md5_hash field
    # (base64-encoded, matching GCS's actual object metadata), not a security hash.
    expected_md5 = base64.b64encode(hashlib.md5(original).digest()).decode("ascii")  # noqa: S324
    assert meta.md5_hash == expected_md5


def test_upload_blob_into_missing_bucket_raises(storage):
    with pytest.raises(BucketNotFoundError):
        storage.upload_blob("missing-bucket", "name", b"data")


def test_download_missing_blob_raises(storage):
    storage.create_bucket("my-bucket")
    with pytest.raises(BlobNotFoundError):
        storage.download_blob("my-bucket", "nope.txt")


def test_download_blob_from_missing_bucket_raises(storage):
    with pytest.raises(BucketNotFoundError):
        storage.download_blob("missing-bucket", "name")


def test_get_blob_metadata_returns_metadata_without_data(storage):
    storage.create_bucket("my-bucket")
    storage.upload_blob("my-bucket", "a.txt", b"12345")
    meta = storage.get_blob_metadata("my-bucket", "a.txt")
    assert meta.size == 5


def test_delete_blob_removes_it(storage):
    storage.create_bucket("my-bucket")
    storage.upload_blob("my-bucket", "a.txt", b"data")
    storage.delete_blob("my-bucket", "a.txt")
    assert not storage.blob_exists("my-bucket", "a.txt")


def test_delete_missing_blob_raises(storage):
    storage.create_bucket("my-bucket")
    with pytest.raises(BlobNotFoundError):
        storage.delete_blob("my-bucket", "nope.txt")


def test_list_blobs_sorted_by_name(storage):
    storage.create_bucket("my-bucket")
    storage.upload_blob("my-bucket", "z.txt", b"z")
    storage.upload_blob("my-bucket", "a.txt", b"a")
    storage.upload_blob("my-bucket", "m.txt", b"m")
    names = [b.name for b in storage.list_blobs("my-bucket")]
    assert names == ["a.txt", "m.txt", "z.txt"]


def test_list_blobs_with_prefix_filters(storage):
    storage.create_bucket("my-bucket")
    storage.upload_blob("my-bucket", "models/a.joblib", b"a")
    storage.upload_blob("my-bucket", "models/b.joblib", b"b")
    storage.upload_blob("my-bucket", "reports/results.json", b"{}")
    names = [b.name for b in storage.list_blobs("my-bucket", prefix="models/")]
    assert names == ["models/a.joblib", "models/b.joblib"]


def test_first_upload_of_a_name_has_generation_one(storage):
    storage.create_bucket("my-bucket")
    meta = storage.upload_blob("my-bucket", "a.txt", b"version one")
    assert meta.generation == 1


def test_overwriting_an_existing_name_increments_generation_and_replaces_content(storage):
    # This is the core GCS-specific behavior this emulator exists to model
    # (see gcs_storage.py's module docstring): generation, not a content
    # hash, is GCS's versioning identity, and it strictly increases.
    storage.create_bucket("my-bucket")
    meta1 = storage.upload_blob("my-bucket", "a.txt", b"version one")
    meta2 = storage.upload_blob("my-bucket", "a.txt", b"version two, longer")
    assert meta2.generation == meta1.generation + 1

    data, meta = storage.download_blob("my-bucket", "a.txt")
    assert data == b"version two, longer"
    assert meta.size == len(b"version two, longer")
    assert meta.generation == meta2.generation


def test_generation_keeps_incrementing_across_many_overwrites(storage):
    storage.create_bucket("my-bucket")
    generations = []
    for i in range(5):
        meta = storage.upload_blob("my-bucket", "counter.txt", f"version {i}".encode())
        generations.append(meta.generation)
    assert generations == [1, 2, 3, 4, 5]


def test_md5_hash_is_base64_encoded_not_hex(storage):
    # A deliberate contrast with Milestone 10's S3 emulator, which uses a
    # hex-encoded MD5 as the ETag -- real GCS's md5Hash field is base64.
    storage.create_bucket("my-bucket")
    data = b"check the encoding"
    meta = storage.upload_blob("my-bucket", "a.txt", data)
    # A valid base64 string decodes back to exactly a 16-byte MD5 digest.
    decoded = base64.b64decode(meta.md5_hash)
    assert len(decoded) == 16
    assert decoded == hashlib.md5(data).digest()  # noqa: S324 — content-integrity check, not security use
    # And it is NOT the same string as the hex digest (the S3-style
    # encoding), confirming this isn't accidentally just reusing hex.
    assert meta.md5_hash != hashlib.md5(data).hexdigest()  # noqa: S324


def test_crc32c_round_trips_for_an_empty_and_nonempty_payload(storage):
    storage.create_bucket("my-bucket")
    meta_empty = storage.upload_blob("my-bucket", "empty.bin", b"")
    meta_data = storage.upload_blob("my-bucket", "data.bin", b"some real bytes")
    decoded_empty = base64.b64decode(meta_empty.crc32c)
    decoded_data = base64.b64decode(meta_data.crc32c)
    assert len(decoded_empty) == 4
    assert len(decoded_data) == 4
    assert meta_empty.crc32c != meta_data.crc32c


def test_metadata_persists_across_a_fresh_storage_instance(tmp_path):
    root = tmp_path / "gcs-root"
    storage1 = GCSStorage(root)
    storage1.create_bucket("my-bucket")
    storage1.upload_blob("my-bucket", "a.txt", b"persisted data")

    # Simulate a process restart: a brand-new GCSStorage pointed at the same
    # root directory should see everything the first instance wrote,
    # including the generation counter.
    storage2 = GCSStorage(root)
    assert storage2.bucket_exists("my-bucket")
    data, meta = storage2.download_blob("my-bucket", "a.txt")
    assert data == b"persisted data"
    assert meta.name == "a.txt"
    assert meta.generation == 1

    meta2 = storage2.upload_blob("my-bucket", "a.txt", b"persisted data v2")
    assert meta2.generation == 2
