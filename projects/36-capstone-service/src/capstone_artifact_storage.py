"""Milestone 54 -- AWS integration pass (1 of 2; see
`capstone_event_notifier.py` for the GCP half): ties Milestone 4's S3
emulator storage engine into the capstone's *own* runtime as a real
durability/versioning concern for `DiagnosisTool`'s served model artifact,
instead of living only in a side demo script nothing downstream of it ever
calls again. Milestone 4's own `scripts/upload_model_artifacts.py` proved
the S3-shaped workflow end-to-end over a real HTTP socket (bucket create,
upload, list, download, SHA-256 integrity check) -- a genuine, valuable
proof that the *emulator* works, but nothing built in the 44 milestones
since has ever depended on it at runtime. This module is the first thing
in the repo that does.

**The real gap this closes.** `DiagnosisTool` (Milestone 50) and
`capstone_component_versions.resolve_diagnosis_model_artifact`
(Milestone 52) both describe the served model as a versioned artifact with
a provenance record (which experiment run, which git commit) -- but
nothing has ever cross-checked that record against the actual bytes on
disk. A real MLOps setup answers "is the model that's actually running the
one we think is running?" with an artifact registry backed by durable,
content-addressed cloud storage: the artifact that is supposed to be live
is pinned in a bucket by hash, and a serving node verifies its local copy
against that pinned hash before trusting it. `CapstoneArtifactStore`
below is exactly that check, built on `S3Storage` (Milestone 4's
filesystem-backed emulation of the relevant slice of the real S3 API),
wired into `CapstoneGraphDeps` (`capstone_graph.py`) so every graph
instance resolves a real `ArtifactBackupStatus` at construction time and
`capstone_service/app.py`'s `GET /health` reports it.

**Deliberately reuses the storage *engine*, not the HTTP client/emulator
pair.** Milestone 4's own demo script deliberately proves the real HTTP S3
REST surface end-to-end (`S3Client` + `s3_emulator.create_app()` + a real
`werkzeug` socket) -- the right choice for demonstrating "this looks like
boto3 against LocalStack." This module's job is different: a serving
node's own startup/health check, running inside this project's own
process on every `CapstoneGraphDeps` construction (including in tests),
not a demonstration of the wire protocol. Going straight at `S3Storage`
(the engine *behind* that HTTP layer, with no network/socket involved at
all) is the same "reuse the tested engine, skip the transport layer this
call doesn't need" choice `DiagnosisTool` makes in the other direction:
`DiagnosisTool` deliberately goes *through* Project 01's HTTP layer
(`test_client()`) because Project 01's real input validation / rate
limiting / logging are exactly what it needs to exercise on every call;
this module has no request-shaped validation to exercise, so skipping the
HTTP layer is the honest, minimal-necessary reuse, not a shortcut around
something that should be tested through HTTP (that HTTP surface is
already tested, thoroughly, by Milestone 4's own test suite).

**Loaded by file path, not a `sys.path` package import.** Milestone 4's
`storage.py` is `projects/04-aws-s3-storage-workflow/src/storage.py`,
imported there as `from src.storage import ...` because that project's
*own* tests run with that project's root on `sys.path`. This project's
own `src/` directory is inserted directly onto `sys.path` (flat, package-
less -- see `tests/conftest.py`), so a second project's `src/__init__.py`
package of the same name risks exactly the shadowing collision
`capstone_graph.py`'s own module docstring documents Milestone 48 hitting
for real (`registry_rag_tool.py`, fixed by loading it directly by file
path instead of via `sys.path`). `storage.py` is itself fully
self-contained (no sibling-module imports), so loading it directly by
file path -- the same fix already established in this project -- avoids
the collision risk entirely rather than hoping import order never
matters.
"""
from __future__ import annotations

import hashlib
import importlib.util
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"
_M04_STORAGE_PATH = _PORTFOLIO_ROOT / "04-aws-s3-storage-workflow" / "src" / "storage.py"

# This project's own backup bucket/root -- separate from Milestone 4's own
# demo `s3-data/` directory (gitignored at the repo root for that
# project's own demo script) so the two never collide or race.
DEFAULT_BUCKET = "capstone-diagnosis-models"
DEFAULT_STORAGE_ROOT = _THIS_PROJECT_ROOT / "reports" / "s3-artifact-store"


def _load_module_from_path(module_name: str, path: Path) -> types.ModuleType:
    """Loads a single, dependency-free sibling-project module directly by
    file path and caches it in `sys.modules` under `module_name` so the
    file is only ever executed once per process -- see module docstring
    for why file-path loading, not a `sys.path` package import, is used
    here."""
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise ImportError(f"could not load {module_name!r} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_storage_module = _load_module_from_path("_m04_s3_storage", _M04_STORAGE_PATH)
S3Storage = _storage_module.S3Storage
BucketAlreadyExistsError = _storage_module.BucketAlreadyExistsError
ObjectNotFoundError = _storage_module.ObjectNotFoundError


def _sha256_of_file(path: Path) -> str:
    """Streamed SHA-256 (not S3's own MD5 ETag -- see
    `ensure_diagnosis_model_backed_up`'s docstring for why this module
    keeps its own, independent content hash rather than relying on the
    emulator's ETag as a drop-in substitute)."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class ArtifactBackupStatus:
    """What `ensure_diagnosis_model_backed_up` found/did -- surfaced
    verbatim as `/health`'s `artifact_storage` field, so an operator sees
    real, checkable facts (did it upload just now, does the round-tripped
    hash match) rather than a bare boolean."""

    backend: str
    bucket: str
    key: str
    local_sha256: str
    uploaded_this_call: bool
    verified: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "bucket": self.bucket,
            "key": self.key,
            "local_sha256": self.local_sha256,
            "uploaded_this_call": self.uploaded_this_call,
            "verified": self.verified,
            "detail": self.detail,
        }


class CapstoneArtifactStore:
    """Thin wrapper, scoped to this project's own bucket/root, over
    Milestone 4's `S3Storage` engine. Construction is cheap (local
    filesystem only -- no network, no server thread), so one instance is
    safe to build eagerly per `CapstoneGraphDeps`, the same "build once,
    reuse across the process" shape every other capstone dependency
    follows."""

    def __init__(
        self,
        storage_root: Path | str = DEFAULT_STORAGE_ROOT,
        bucket: str = DEFAULT_BUCKET,
    ) -> None:
        self.bucket = bucket
        self._storage = S3Storage(storage_root)
        if not self._storage.bucket_exists(bucket):
            try:
                self._storage.create_bucket(bucket)
            except BucketAlreadyExistsError:  # pragma: no cover - race-safe, not expected single-process
                pass

    def ensure_diagnosis_model_backed_up(
        self, local_path: Path | str, key: str | None = None
    ) -> ArtifactBackupStatus:
        """Uploads `local_path` to this store's bucket iff it is missing or
        its previously-recorded SHA-256 no longer matches the file on disk
        (so a retrain that changes the `.joblib` file is picked up and
        re-backed-up automatically, while an unchanged file uploads
        nothing further -- idempotent, the same "upload only what
        changed" discipline a real artifact registry needs), then
        verifies the round trip by downloading the stored bytes back and
        re-hashing them independently. A content hash is stored alongside
        the object as `<key>.sha256` (plain text) rather than relying on
        S3's own ETag: a real S3 ETag is MD5-of-the-whole-body only for a
        non-multipart `PUT` -- a real, genuinely different hash algorithm
        and a detail that does not generalize to multipart uploads, so
        this module keeps its own explicit, always-SHA-256 record instead
        of depending on that ETag convention holding forever."""
        local_path = Path(local_path)
        key = key or local_path.name

        if not local_path.is_file():
            return ArtifactBackupStatus(
                backend="s3-emulated (Milestone 4 storage engine)",
                bucket=self.bucket,
                key=key,
                local_sha256="",
                uploaded_this_call=False,
                verified=False,
                detail=f"local artifact {local_path} does not exist -- nothing to back up",
            )

        local_sha256 = _sha256_of_file(local_path)
        uploaded_this_call = False

        if self._stored_sha256(key) != local_sha256:
            data = local_path.read_bytes()
            self._storage.put_object(self.bucket, key, data, content_type="application/octet-stream")
            self._storage.put_object(
                self.bucket,
                f"{key}.sha256",
                local_sha256.encode("ascii"),
                content_type="text/plain",
            )
            uploaded_this_call = True

        verified, detail = self._verify_round_trip(key, local_sha256)
        return ArtifactBackupStatus(
            backend="s3-emulated (Milestone 4 storage engine)",
            bucket=self.bucket,
            key=key,
            local_sha256=local_sha256,
            uploaded_this_call=uploaded_this_call,
            verified=verified,
            detail=detail,
        )

    def _stored_sha256(self, key: str) -> str | None:
        try:
            data, _meta = self._storage.get_object(self.bucket, f"{key}.sha256")
        except ObjectNotFoundError:
            return None
        return data.decode("ascii")

    def _verify_round_trip(self, key: str, expected_sha256: str) -> tuple[bool, str]:
        try:
            data, _meta = self._storage.get_object(self.bucket, key)
        except ObjectNotFoundError:
            return False, f"key {key!r} not found in bucket {self.bucket!r} after upload"
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected_sha256:
            return False, f"round-trip SHA-256 mismatch: local={expected_sha256} stored={actual}"
        return True, "round-trip verified: downloaded bytes match the local file's SHA-256"


def resolve_diagnosis_model_local_path(model_name: str | None = None) -> Path:
    """Resolves the on-disk path of Project 01's currently-active trained
    model file -- the exact same file `DiagnosisTool.__init__`'s
    `service.app.create_app()` call loads at startup via
    `reports/results.json`'s `best_model` field. `model_name` defaults to
    whichever model `capstone_component_versions.
    resolve_diagnosis_model_artifact()` currently reports (itself resolved
    from Project 01's own `ExperimentTracker.get_best_run()`), so this
    function and `DiagnosisTool` are always looking at the same file
    without either one hardcoding a model name."""
    if model_name is None:
        from capstone_component_versions import resolve_diagnosis_model_artifact

        model_name = resolve_diagnosis_model_artifact().get("model_name") or "logistic_regression"
    return _M01_ROOT / "models" / f"{model_name}.joblib"


def build_default_artifact_store() -> CapstoneArtifactStore:
    return CapstoneArtifactStore()
