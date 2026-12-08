"""The actual "AWS fundamentals" workflow this milestone asks for: upload
Project 01's real model artifacts to the emulated S3 bucket, list them back,
retrieve each one, and verify the retrieved bytes are byte-for-byte identical
to the original file (via SHA-256, not just "it returned 200").

This is written entirely against ``s3_client.S3Client``'s boto3-shaped
``Bucket=``/``Key=``/``Body=`` API, so it would run unmodified against a
real ``boto3.client("s3", endpoint_url=...)`` pointed at real LocalStack or
real AWS S3 -- only the client construction in the caller would change.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .s3_client import S3Client


@dataclass
class ArtifactUploadResult:
    local_path: str
    key: str
    size_bytes: int
    local_sha256: str
    retrieved_sha256: str
    integrity_ok: bool
    etag: Optional[str] = None


@dataclass
class WorkflowReport:
    bucket: str
    started_at: float
    finished_at: float = field(default_factory=time.time)
    uploads: list[ArtifactUploadResult] = field(default_factory=list)

    @property
    def all_integrity_ok(self) -> bool:
        return all(u.integrity_ok for u in self.uploads)

    def to_dict(self) -> dict:
        return {
            "bucket": self.bucket,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_seconds": round(self.finished_at - self.started_at, 4),
            "all_integrity_ok": self.all_integrity_ok,
            "uploads": [
                {
                    "local_path": u.local_path,
                    "key": u.key,
                    "size_bytes": u.size_bytes,
                    "local_sha256": u.local_sha256,
                    "retrieved_sha256": u.retrieved_sha256,
                    "integrity_ok": u.integrity_ok,
                    "etag": u.etag,
                }
                for u in self.uploads
            ],
        }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _guess_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    return {
        ".json": "application/json",
        ".joblib": "application/octet-stream",
        ".jsonl": "application/x-ndjson",
        ".db": "application/octet-stream",
    }.get(suffix, "application/octet-stream")


def upload_artifacts(
    client: S3Client,
    bucket: str,
    local_files: list[Path],
    key_prefix: str = "project-01-artifacts/",
) -> WorkflowReport:
    """Create ``bucket`` (if needed), upload every file in ``local_files``
    under ``key_prefix``, then immediately read each one back and confirm
    its SHA-256 hash matches the original file on disk."""
    started_at = time.time()

    try:
        client.create_bucket(Bucket=bucket)
    except Exception as e:  # noqa: BLE001 - re-raise only if it's not "already exists"
        if "BucketAlreadyExists" not in str(e):
            raise

    report = WorkflowReport(bucket=bucket, started_at=started_at)

    for local_path in local_files:
        data = local_path.read_bytes()
        key = key_prefix + local_path.name
        content_type = _guess_content_type(local_path)

        put_result = client.put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)

        retrieved = client.get_object(Bucket=bucket, Key=key)
        retrieved_bytes = retrieved["Body"].read()

        local_hash = _sha256(data)
        retrieved_hash = _sha256(retrieved_bytes)

        report.uploads.append(
            ArtifactUploadResult(
                local_path=str(local_path),
                key=key,
                size_bytes=len(data),
                local_sha256=local_hash,
                retrieved_sha256=retrieved_hash,
                integrity_ok=(local_hash == retrieved_hash),
                etag=put_result.get("ETag"),
            )
        )

    report.finished_at = time.time()
    return report


def list_uploaded_keys(client: S3Client, bucket: str, key_prefix: str = "project-01-artifacts/") -> list[str]:
    listing = client.list_objects_v2(Bucket=bucket, Prefix=key_prefix)
    return [obj["Key"] for obj in listing["Contents"]]
