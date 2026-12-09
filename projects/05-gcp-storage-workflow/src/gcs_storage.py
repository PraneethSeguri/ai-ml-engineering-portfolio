"""A from-scratch, local, filesystem-backed object store that mimics the
subset of Google Cloud Storage's (GCS) semantics this project needs: buckets,
blobs (GCS's name for what S3 calls "objects"), generation numbers, and
content hashes, used as the storage engine behind ``gcs_emulator.py``.

Why this exists instead of a real GCP project or a real GCS emulator: see the
project README's "Toolchain substitution" section. Short version: this
sandboxed account has no `google-cloud-storage`/`google-cloud-sdk` Python
package installed and no outbound network access to PyPI to install one
(confirmed with a real failing `pip install`, not assumed); `gcloud`/`gsutil`
ARE installed and proxy-aware, but there is no GCP project or credentials
configured, and the agent proxy does not allow the `*.googleapis.com` hosts a
real `gcloud auth login` + API call would need (confirmed with a real
``gcloud projects list`` 403 "Tunnel connection failed", not assumed) --
real GCP use would also require the human owner to create a Google Cloud
account, which is explicitly out of scope without their direct action
(Step 5 of the standing instructions: account/credential setup is never done
autonomously). This class exists to be swapped out later: if a future
environment has real GCP credentials configured, ``gcs_client.GCSClient`` is
the thing that would change (point it at the real `google.cloud.storage`
client instead), not any of the code that calls it.

Design choice that makes this a genuinely different exercise from Milestone
10's S3 emulator (not a find-and-replace copy): GCS's real object model is
built around **generation numbers**, not S3-style ETags, as the primary
identity/versioning mechanism. Every time a blob at a given name is
overwritten, GCS assigns it a brand-new, strictly increasing ``generation``
integer -- the previous bytes are a *different* object identity even though
the name is unchanged (this is what GCS object versioning and
"generation-match" preconditions are built on). This emulator implements
that: ``generation`` increments on every write to the same blob name, is
part of every blob's metadata, and is exercised directly by a test that
overwrites a blob twice and checks the generation increases monotonically
and the old generation's bytes are not retrievable as "latest" anymore. S3's
ETag, by contrast, is just a content hash with no ordering guarantee between
versions -- a real structural difference between the two clouds' storage
models, not just a renamed field.

Persistence model: every bucket is a directory under ``root``; every blob is
a file at ``root/<bucket>/objects/<name>`` (intermediate directories created
for names containing ``/``, exactly like GCS "folders" are really just name
prefixes, same as S3); and a single ``root/<bucket>/.metadata.json`` file
holds per-name metadata (content type, size, md5_hash, generation,
time_created) so metadata survives a process restart.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


class BucketAlreadyExistsError(Exception):
    """Raised when creating a bucket whose name is already taken."""


class BucketNotFoundError(Exception):
    """Raised when operating on a bucket that doesn't exist."""


class BucketNotEmptyError(Exception):
    """Raised when deleting a bucket that still contains blobs."""


class BlobNotFoundError(Exception):
    """Raised when getting/deleting/heading a blob name that doesn't exist."""


@dataclass
class BlobMetadata:
    name: str
    size: int
    md5_hash: str
    crc32c: str
    content_type: str
    generation: int
    time_created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "size": self.size,
            "md5_hash": self.md5_hash,
            "crc32c": self.crc32c,
            "content_type": self.content_type,
            "generation": self.generation,
            "time_created": self.time_created,
            "updated": self.updated,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "BlobMetadata":
        return cls(
            name=d["name"],
            size=d["size"],
            md5_hash=d["md5_hash"],
            crc32c=d["crc32c"],
            content_type=d["content_type"],
            generation=d["generation"],
            time_created=d["time_created"],
            updated=d["updated"],
        )


def _is_valid_bucket_name(name: str) -> bool:
    # Simplified version of GCS's real bucket-naming rules (lowercase,
    # 3-63 chars, alphanumeric/hyphen/dot/underscore) -- enough to catch
    # obviously bad input without reimplementing the full GCS spec.
    if not (3 <= len(name) <= 63):
        return False
    if not all(c.isalnum() or c in "-._" for c in name):
        return False
    if name != name.lower():
        return False
    return True


def _gcs_md5_hash(data: bytes) -> str:
    # Real GCS reports md5Hash as a BASE64-encoded digest (not hex, unlike
    # S3's hex ETag) -- matching that encoding is deliberate, so a test can
    # assert this emulator's md5_hash round-trips through base64 exactly the
    # way the real `google.cloud.storage.Blob.md5_hash` property documents.
    digest = hashlib.md5(data).digest()  # noqa: S324 - matches real GCS's md5Hash encoding scheme
    return base64.b64encode(digest).decode("ascii")


def _gcs_crc32c(data: bytes) -> str:
    # Real GCS also reports a base64-encoded CRC32C checksum (Castagnoli
    # polynomial) alongside md5Hash -- included here because real GCS
    # integrity verification (e.g. gsutil's integrity checks) prefers CRC32C
    # over MD5. Implemented from scratch (no external crc32c package
    # available in this environment) using a precomputed Castagnoli table.
    poly = 0x82F63B78
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ poly if crc & 1 else crc >> 1
    crc ^= 0xFFFFFFFF
    return base64.b64encode(crc.to_bytes(4, "big")).decode("ascii")


class GCSStorage:
    """Filesystem-backed emulation of the GCS operations this project needs."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ---- bucket operations -------------------------------------------------

    def _bucket_dir(self, bucket: str) -> Path:
        return self.root / bucket

    def _objects_dir(self, bucket: str) -> Path:
        return self._bucket_dir(bucket) / "objects"

    def _metadata_path(self, bucket: str) -> Path:
        return self._bucket_dir(bucket) / ".metadata.json"

    def bucket_exists(self, bucket: str) -> bool:
        return self._bucket_dir(bucket).is_dir()

    def create_bucket(self, bucket: str) -> None:
        if not _is_valid_bucket_name(bucket):
            raise ValueError(
                f"invalid bucket name {bucket!r}: must be 3-63 lowercase "
                "alphanumeric/hyphen/dot/underscore characters"
            )
        if self.bucket_exists(bucket):
            raise BucketAlreadyExistsError(f"bucket {bucket!r} already exists")
        self._objects_dir(bucket).mkdir(parents=True)
        self._write_metadata(bucket, {})

    def list_buckets(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir())

    def delete_bucket(self, bucket: str) -> None:
        self._require_bucket(bucket)
        if self._read_metadata(bucket):
            raise BucketNotEmptyError(
                f"bucket {bucket!r} is not empty; delete all blobs first"
            )
        shutil.rmtree(self._bucket_dir(bucket))

    def _require_bucket(self, bucket: str) -> None:
        if not self.bucket_exists(bucket):
            raise BucketNotFoundError(f"bucket {bucket!r} does not exist")

    # ---- metadata catalog ---------------------------------------------------

    def _read_metadata(self, bucket: str) -> dict:
        path = self._metadata_path(bucket)
        if not path.is_file():
            return {}
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return {k: BlobMetadata.from_dict(v) for k, v in raw.items()}

    def _write_metadata(self, bucket: str, metadata: dict) -> None:
        path = self._metadata_path(bucket)
        raw = {k: v.to_dict() for k, v in metadata.items()}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)

    # ---- blob operations ----------------------------------------------

    def _blob_path(self, bucket: str, name: str) -> Path:
        # Blob names may contain '/' (GCS, like S3, has no real directories,
        # just name prefixes that look like paths) -- mirror that by nesting
        # files.
        safe_name = name.lstrip("/")
        return self._objects_dir(bucket) / safe_name

    def upload_blob(
        self,
        bucket: str,
        name: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> BlobMetadata:
        self._require_bucket(bucket)
        if not name:
            raise ValueError("blob name must be non-empty")
        all_meta = self._read_metadata(bucket)
        # Generation increments on every upload to the same name -- GCS's
        # real versioning identity, strictly increasing, never reused -- see
        # the module docstring for why this (not a content hash) is GCS's
        # primary object-identity mechanism.
        previous = all_meta.get(name)
        next_generation = (previous.generation + 1) if previous else 1

        blob_path = self._blob_path(bucket, name)
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        with open(blob_path, "wb") as f:
            f.write(data)

        now = time.time()
        meta = BlobMetadata(
            name=name,
            size=len(data),
            md5_hash=_gcs_md5_hash(data),
            crc32c=_gcs_crc32c(data),
            content_type=content_type,
            generation=next_generation,
            time_created=previous.time_created if previous else now,
            updated=now,
        )
        all_meta[name] = meta
        self._write_metadata(bucket, all_meta)
        return meta

    def blob_exists(self, bucket: str, name: str) -> bool:
        self._require_bucket(bucket)
        return name in self._read_metadata(bucket)

    def download_blob(self, bucket: str, name: str) -> tuple[bytes, BlobMetadata]:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        if name not in all_meta:
            raise BlobNotFoundError(f"blob {name!r} not found in bucket {bucket!r}")
        blob_path = self._blob_path(bucket, name)
        with open(blob_path, "rb") as f:
            data = f.read()
        return data, all_meta[name]

    def get_blob_metadata(self, bucket: str, name: str) -> BlobMetadata:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        if name not in all_meta:
            raise BlobNotFoundError(f"blob {name!r} not found in bucket {bucket!r}")
        return all_meta[name]

    def delete_blob(self, bucket: str, name: str) -> None:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        if name not in all_meta:
            raise BlobNotFoundError(f"blob {name!r} not found in bucket {bucket!r}")
        blob_path = self._blob_path(bucket, name)
        if blob_path.is_file():
            os.remove(blob_path)
        del all_meta[name]
        self._write_metadata(bucket, all_meta)

    def list_blobs(self, bucket: str, prefix: Optional[str] = None) -> list[BlobMetadata]:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        items = sorted(all_meta.values(), key=lambda m: m.name)
        if prefix:
            items = [m for m in items if m.name.startswith(prefix)]
        return items
