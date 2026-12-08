"""A from-scratch, local, filesystem-backed object store that mimics the
subset of Amazon S3's semantics this project needs (buckets, objects, keys,
prefixes, ETags), used as the storage engine behind ``s3_emulator.py``.

Why this exists instead of real S3 or LocalStack: see the project README's
"Toolchain substitution" section. Short version: this sandboxed account has
no outbound network access to either PyPI (so ``boto3``/``moto`` cannot be
installed) or Docker Hub (so the real ``localstack/localstack`` image cannot
be pulled), both confirmed with real failing commands, not assumed. This
class exists to be swapped out later: if a future environment has real
LocalStack + boto3 available, ``s3_client.S3Client`` is the thing that would
change (point it at a real boto3 S3 client instead), not any of the code
that calls it.

Persistence model: every bucket is a directory under ``root``; every object
is a file at ``root/<bucket>/objects/<key>`` (with intermediate directories
created for keys containing ``/``, just like real S3 "folders" are really
just key prefixes); and a single ``root/<bucket>/.metadata.json`` file holds
per-key metadata (content type, size, ETag, last-modified) so metadata
survives a process restart exactly like a real object store's catalog would.
"""

from __future__ import annotations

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
    """Raised when deleting a bucket that still contains objects."""


class ObjectNotFoundError(Exception):
    """Raised when getting/deleting/heading a key that doesn't exist."""


@dataclass
class ObjectMetadata:
    key: str
    size: int
    etag: str
    content_type: str
    last_modified: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "size": self.size,
            "etag": self.etag,
            "content_type": self.content_type,
            "last_modified": self.last_modified,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ObjectMetadata":
        return cls(
            key=d["key"],
            size=d["size"],
            etag=d["etag"],
            content_type=d["content_type"],
            last_modified=d["last_modified"],
        )


def _is_valid_bucket_name(name: str) -> bool:
    # Simplified version of S3's real bucket-naming rules (lowercase,
    # 3-63 chars, alphanumeric/hyphen) -- enough to catch obviously bad
    # input without reimplementing the full AWS spec.
    if not (3 <= len(name) <= 63):
        return False
    if not all(c.isalnum() or c in "-." for c in name):
        return False
    if name != name.lower():
        return False
    return True


class S3Storage:
    """Filesystem-backed emulation of the S3 operations this project needs."""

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
                "alphanumeric/hyphen/dot characters"
            )
        if self.bucket_exists(bucket):
            raise BucketAlreadyExistsError(f"bucket {bucket!r} already exists")
        self._objects_dir(bucket).mkdir(parents=True)
        self._write_metadata(bucket, {})

    def list_buckets(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            p.name for p in self.root.iterdir() if p.is_dir()
        )

    def delete_bucket(self, bucket: str) -> None:
        self._require_bucket(bucket)
        if self._read_metadata(bucket):
            raise BucketNotEmptyError(
                f"bucket {bucket!r} is not empty; delete all objects first"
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
        return {k: ObjectMetadata.from_dict(v) for k, v in raw.items()}

    def _write_metadata(self, bucket: str, metadata: dict) -> None:
        path = self._metadata_path(bucket)
        raw = {k: v.to_dict() for k, v in metadata.items()}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(raw, f, indent=2)

    # ---- object operations ----------------------------------------------

    def _object_path(self, bucket: str, key: str) -> Path:
        # Keys may contain '/' (S3 has no real directories, just key
        # prefixes that look like paths) -- mirror that by nesting files.
        safe_key = key.lstrip("/")
        return self._objects_dir(bucket) / safe_key

    def put_object(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> ObjectMetadata:
        self._require_bucket(bucket)
        if not key:
            raise ValueError("object key must be non-empty")
        obj_path = self._object_path(bucket, key)
        obj_path.parent.mkdir(parents=True, exist_ok=True)
        with open(obj_path, "wb") as f:
            f.write(data)
        etag = hashlib.md5(data).hexdigest()  # noqa: S324 - matches real S3's ETag scheme for non-multipart uploads
        meta = ObjectMetadata(
            key=key, size=len(data), etag=etag, content_type=content_type
        )
        all_meta = self._read_metadata(bucket)
        all_meta[key] = meta
        self._write_metadata(bucket, all_meta)
        return meta

    def object_exists(self, bucket: str, key: str) -> bool:
        self._require_bucket(bucket)
        return key in self._read_metadata(bucket)

    def get_object(self, bucket: str, key: str) -> tuple[bytes, ObjectMetadata]:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        if key not in all_meta:
            raise ObjectNotFoundError(f"key {key!r} not found in bucket {bucket!r}")
        obj_path = self._object_path(bucket, key)
        with open(obj_path, "rb") as f:
            data = f.read()
        return data, all_meta[key]

    def head_object(self, bucket: str, key: str) -> ObjectMetadata:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        if key not in all_meta:
            raise ObjectNotFoundError(f"key {key!r} not found in bucket {bucket!r}")
        return all_meta[key]

    def delete_object(self, bucket: str, key: str) -> None:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        if key not in all_meta:
            raise ObjectNotFoundError(f"key {key!r} not found in bucket {bucket!r}")
        obj_path = self._object_path(bucket, key)
        if obj_path.is_file():
            os.remove(obj_path)
        del all_meta[key]
        self._write_metadata(bucket, all_meta)

    def list_objects(self, bucket: str, prefix: Optional[str] = None) -> list[ObjectMetadata]:
        self._require_bucket(bucket)
        all_meta = self._read_metadata(bucket)
        items = sorted(all_meta.values(), key=lambda m: m.key)
        if prefix:
            items = [m for m in items if m.key.startswith(prefix)]
        return items
