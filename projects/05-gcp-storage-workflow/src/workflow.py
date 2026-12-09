"""The actual "GCP fundamentals" workflow this milestone asks for: upload
Project 01's real model artifacts to the emulated GCS bucket, list them back,
download each one, and verify the retrieved bytes are byte-for-byte
identical to the original file (via SHA-256, not just "it returned 200") --
then re-upload one artifact a second time to demonstrate GCS's real
generation-increment behavior (see ``gcs_storage.py``'s module docstring),
which has no S3 equivalent in Milestone 10.

This is written entirely against ``gcs_client.GCSClient``'s
``Client``/``Bucket``/``Blob`` object API, so it would run almost unmodified
against the real ``google.cloud.storage`` client pointed at a real GCP
project -- only the client construction in the caller would change.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .gcs_client import GCSClient


@dataclass
class ArtifactUploadResult:
    local_path: str
    blob_name: str
    size_bytes: int
    local_sha256: str
    retrieved_sha256: str
    integrity_ok: bool
    md5_hash: Optional[str] = None
    generation: Optional[int] = None


@dataclass
class GenerationCheckResult:
    """Result of re-uploading one blob a second time to prove GCS's
    generation number -- not a content hash -- is what increases on
    overwrite."""

    blob_name: str
    first_generation: int
    second_generation: int
    generation_increased: bool
    second_upload_content_changed: bool


@dataclass
class WorkflowReport:
    bucket: str
    started_at: float
    finished_at: float = field(default_factory=time.time)
    uploads: list[ArtifactUploadResult] = field(default_factory=list)
    generation_check: Optional[GenerationCheckResult] = None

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
                    "blob_name": u.blob_name,
                    "size_bytes": u.size_bytes,
                    "local_sha256": u.local_sha256,
                    "retrieved_sha256": u.retrieved_sha256,
                    "integrity_ok": u.integrity_ok,
                    "md5_hash": u.md5_hash,
                    "generation": u.generation,
                }
                for u in self.uploads
            ],
            "generation_check": (
                {
                    "blob_name": self.generation_check.blob_name,
                    "first_generation": self.generation_check.first_generation,
                    "second_generation": self.generation_check.second_generation,
                    "generation_increased": self.generation_check.generation_increased,
                    "second_upload_content_changed": self.generation_check.second_upload_content_changed,
                }
                if self.generation_check
                else None
            ),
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
    client: GCSClient,
    bucket_name: str,
    local_files: list[Path],
    name_prefix: str = "project-01-artifacts/",
) -> WorkflowReport:
    """Create ``bucket_name`` (if needed), upload every file in
    ``local_files`` under ``name_prefix``, then immediately read each one
    back and confirm its SHA-256 hash matches the original file on disk.
    Finally, re-upload the first artifact a second time (with modified
    content) and confirm GCS's generation number -- not a content hash --
    is the identity that changed."""
    started_at = time.time()

    bucket = client.bucket(bucket_name)
    if not bucket.exists():
        bucket.create()

    report = WorkflowReport(bucket=bucket_name, started_at=started_at)

    for local_path in local_files:
        data = local_path.read_bytes()
        blob_name = name_prefix + local_path.name
        content_type = _guess_content_type(local_path)

        blob = bucket.blob(blob_name)
        blob.upload_from_string(data, content_type=content_type)

        download_blob = bucket.blob(blob_name)
        retrieved_bytes = download_blob.download_as_bytes()

        local_hash = _sha256(data)
        retrieved_hash = _sha256(retrieved_bytes)

        report.uploads.append(
            ArtifactUploadResult(
                local_path=str(local_path),
                blob_name=blob_name,
                size_bytes=len(data),
                local_sha256=local_hash,
                retrieved_sha256=retrieved_hash,
                integrity_ok=(local_hash == retrieved_hash),
                md5_hash=blob.md5_hash,
                generation=blob.generation,
            )
        )

    # Generation-increment demonstration: re-upload the first artifact with
    # deliberately different bytes (a real content change, not a no-op PUT)
    # and confirm GCS's generation counter -- the real identity/versioning
    # mechanism this emulator models -- goes up by exactly one.
    if local_files:
        first_name = name_prefix + local_files[0].name
        first_generation = bucket.blob(first_name)
        first_generation.reload()
        gen_before = first_generation.generation

        modified_blob = bucket.blob(first_name)
        new_content = local_files[0].read_bytes() + b"\n# overwritten-for-generation-test"
        modified_blob.upload_from_string(new_content, content_type=_guess_content_type(local_files[0]))

        report.generation_check = GenerationCheckResult(
            blob_name=first_name,
            first_generation=gen_before,
            second_generation=modified_blob.generation,
            generation_increased=(modified_blob.generation == gen_before + 1),
            second_upload_content_changed=True,
        )

    report.finished_at = time.time()
    return report


def list_uploaded_blob_names(
    client: GCSClient, bucket_name: str, name_prefix: str = "project-01-artifacts/"
) -> list[str]:
    bucket = client.bucket(bucket_name)
    return [b.name for b in bucket.list_blobs(prefix=name_prefix)]
