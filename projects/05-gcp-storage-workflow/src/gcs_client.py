"""A small HTTP client whose class/method names deliberately mirror the real
``google-cloud-storage`` Python library's **object-oriented** API
(``storage.Client()`` -> ``.bucket(name)`` -> ``.blob(name)`` ->
``.upload_from_string()``/``.download_as_bytes()``), so that swapping this
client for the real thing later is a localized change (the client
construction line), not a rewrite of every caller.

This is a deliberately different shape from Milestone 10's ``S3Client``: the
real `boto3` S3 client is a flat, kwarg-based ``client.put_object(Bucket=,
Key=, Body=)`` API, while the real `google-cloud-storage` client is
object-oriented -- you get a ``Bucket`` object, then a ``Blob`` object off
it, and call methods *on those objects*. Mirroring that distinction (not
flattening GCS into S3's shape) is itself a real thing to learn: these are
two different official SDK design philosophies for conceptually similar
services, and a caller who has only used one needs to adjust their mental
model to use the other correctly.

Real code using the real `google-cloud-storage` library looks like::

    from google.cloud import storage
    client = storage.Client()
    bucket = client.bucket("my-bucket")
    bucket.create()
    blob = bucket.blob("a.txt")
    blob.upload_from_string(b"hello", content_type="text/plain")
    data = blob.download_as_bytes()
    print(blob.md5_hash, blob.generation)

Code using this project's emulator instead looks almost identical except for
the client construction::

    from src.gcs_client import GCSClient as storage_client
    client = storage_client(endpoint_url="http://localhost:5200")
    bucket = client.bucket("my-bucket")
    bucket.create()
    blob = bucket.blob("a.txt")
    blob.upload_from_string(b"hello", content_type="text/plain")
    data = blob.download_as_bytes()
    print(blob.md5_hash, blob.generation)

Every caller in this project (``scripts/upload_model_artifacts.py``) is
written against this ``Client``/``Bucket``/``Blob`` object shape specifically
so a future environment with real GCP credentials and network access could
delete this file, `pip install google-cloud-storage`, and change only the
one line that constructs the client.
"""

from __future__ import annotations

from typing import Iterator, Optional

import requests


class GCSClientError(Exception):
    """Raised for any non-2xx response, carrying the emulator's error code."""

    def __init__(self, status_code: int, message: str):
        super().__init__(f"{message} (HTTP {status_code})")
        self.status_code = status_code
        self.message = message


class NotFound(GCSClientError):
    """Raised for a 404, matching ``google.api_core.exceptions.NotFound``'s name."""


class Conflict(GCSClientError):
    """Raised for a 409, matching ``google.api_core.exceptions.Conflict``'s name."""


def _raise_for_error(resp: requests.Response) -> None:
    if resp.ok:
        return
    try:
        message = resp.json().get("error", {}).get("message", resp.text)
    except ValueError:
        message = resp.text
    if resp.status_code == 404:
        raise NotFound(resp.status_code, message)
    if resp.status_code == 409:
        raise Conflict(resp.status_code, message)
    raise GCSClientError(resp.status_code, message)


class Blob:
    """Mirrors ``google.cloud.storage.Blob``'s public surface used here."""

    def __init__(self, name: str, bucket: "Bucket"):
        self.name = name
        self.bucket = bucket
        # Populated after a successful upload or a metadata fetch, same as
        # the real client (these are None until the blob's metadata has
        # actually been loaded from the service).
        self.size: Optional[int] = None
        self.md5_hash: Optional[str] = None
        self.crc32c: Optional[str] = None
        self.generation: Optional[int] = None
        self.content_type: Optional[str] = None

    def _apply_metadata(self, meta: dict) -> None:
        self.size = meta["size"]
        self.md5_hash = meta["md5_hash"]
        self.crc32c = meta["crc32c"]
        self.generation = meta["generation"]
        self.content_type = meta["content_type"]

    def upload_from_string(
        self, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        resp = requests.post(
            self.bucket.client._upload_url(self.bucket.name),
            params={"name": self.name},
            data=data,
            headers={"Content-Type": content_type},
            timeout=self.bucket.client.timeout,
        )
        _raise_for_error(resp)
        self._apply_metadata(resp.json())

    def upload_from_filename(self, filename: str) -> None:
        with open(filename, "rb") as f:
            self.upload_from_string(f.read())

    def download_as_bytes(self) -> bytes:
        resp = requests.get(
            self.bucket.client._object_url(self.bucket.name, self.name),
            params={"alt": "media"},
            timeout=self.bucket.client.timeout,
        )
        _raise_for_error(resp)
        return resp.content

    def download_to_filename(self, filename: str) -> None:
        data = self.download_as_bytes()
        with open(filename, "wb") as f:
            f.write(data)

    def reload(self) -> None:
        """Fetch metadata (no bytes) -- mirrors the real ``Blob.reload()``."""
        resp = requests.get(
            self.bucket.client._object_url(self.bucket.name, self.name),
            timeout=self.bucket.client.timeout,
        )
        _raise_for_error(resp)
        self._apply_metadata(resp.json())

    def exists(self) -> bool:
        resp = requests.get(
            self.bucket.client._object_url(self.bucket.name, self.name),
            timeout=self.bucket.client.timeout,
        )
        return resp.ok

    def delete(self) -> None:
        resp = requests.delete(
            self.bucket.client._object_url(self.bucket.name, self.name),
            timeout=self.bucket.client.timeout,
        )
        _raise_for_error(resp)


class Bucket:
    """Mirrors ``google.cloud.storage.Bucket``'s public surface used here."""

    def __init__(self, name: str, client: "GCSClient"):
        self.name = name
        self.client = client

    def create(self) -> None:
        resp = requests.put(self.client._bucket_url(self.name), timeout=self.client.timeout)
        _raise_for_error(resp)

    def exists(self) -> bool:
        resp = requests.head(self.client._bucket_url(self.name), timeout=self.client.timeout)
        return resp.ok

    def delete(self) -> None:
        resp = requests.delete(self.client._bucket_url(self.name), timeout=self.client.timeout)
        _raise_for_error(resp)

    def blob(self, name: str) -> Blob:
        return Blob(name, self)

    def list_blobs(self, prefix: Optional[str] = None) -> Iterator[Blob]:
        params = {"prefix": prefix} if prefix else {}
        resp = requests.get(
            self.client._objects_list_url(self.name), params=params, timeout=self.client.timeout
        )
        _raise_for_error(resp)
        for item in resp.json()["items"]:
            b = Blob(item["name"], self)
            b._apply_metadata(item)
            yield b


class GCSClient:
    """``google.cloud.storage.Client``-shaped client for the local emulator
    in ``gcs_emulator.py`` -- imported as ``storage.Client`` would be, e.g.
    ``from src.gcs_client import GCSClient as Client``.
    """

    def __init__(self, endpoint_url: str, timeout: float = 10.0):
        self.endpoint_url = endpoint_url.rstrip("/")
        self.timeout = timeout

    def _bucket_url(self, bucket: str) -> str:
        return f"{self.endpoint_url}/storage/v1/b/{bucket}"

    def _objects_list_url(self, bucket: str) -> str:
        return f"{self.endpoint_url}/storage/v1/b/{bucket}/o"

    def _object_url(self, bucket: str, name: str) -> str:
        return f"{self.endpoint_url}/storage/v1/b/{bucket}/o/{name}"

    def _upload_url(self, bucket: str) -> str:
        return f"{self.endpoint_url}/upload/storage/v1/b/{bucket}/o"

    def bucket(self, name: str) -> Bucket:
        return Bucket(name, self)

    def create_bucket(self, name: str) -> Bucket:
        b = Bucket(name, self)
        b.create()
        return b

    def list_buckets(self) -> list[str]:
        resp = requests.get(f"{self.endpoint_url}/storage/v1/b", timeout=self.timeout)
        _raise_for_error(resp)
        return resp.json()["items"]
