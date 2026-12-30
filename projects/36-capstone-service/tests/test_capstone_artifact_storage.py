"""Milestone 54 (AWS half) -- unit tests for `capstone_artifact_storage.py`
in isolation, the same "test the dependency itself, separately from how
the graph wires it in" discipline `test_capstone_run_tracker.py` already
established for Milestone 52's `CapstoneRunTracker`. Every test here uses
a `tmp_path`-backed `CapstoneArtifactStore`, never the real default
`reports/s3-artifact-store/` bucket (see `test_cloud_integration_wiring.py`
for tests that *do* exercise the real default, via `CapstoneGraphDeps`).
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from capstone_artifact_storage import (  # noqa: E402
    CapstoneArtifactStore,
    resolve_diagnosis_model_local_path,
)


@pytest.fixture
def store(tmp_path) -> CapstoneArtifactStore:
    return CapstoneArtifactStore(storage_root=tmp_path / "s3-root", bucket="test-diagnosis-models")


def test_backing_up_a_new_file_uploads_it_and_verifies_the_round_trip(tmp_path, store):
    model_file = tmp_path / "model.joblib"
    model_file.write_bytes(b"fake model bytes v1")

    status = store.ensure_diagnosis_model_backed_up(model_file)

    assert status.bucket == "test-diagnosis-models"
    assert status.key == "model.joblib"
    assert status.uploaded_this_call is True
    assert status.verified is True
    assert status.local_sha256 == hashlib.sha256(b"fake model bytes v1").hexdigest()
    assert "verified" in status.detail.lower()


def test_backing_up_an_unchanged_file_twice_uploads_only_once(tmp_path, store):
    model_file = tmp_path / "model.joblib"
    model_file.write_bytes(b"fake model bytes v1")

    first = store.ensure_diagnosis_model_backed_up(model_file)
    second = store.ensure_diagnosis_model_backed_up(model_file)

    assert first.uploaded_this_call is True
    assert second.uploaded_this_call is False
    assert second.verified is True
    assert second.local_sha256 == first.local_sha256


def test_a_changed_file_is_re_backed_up_with_a_new_hash(tmp_path, store):
    model_file = tmp_path / "model.joblib"
    model_file.write_bytes(b"fake model bytes v1")
    store.ensure_diagnosis_model_backed_up(model_file)

    model_file.write_bytes(b"fake model bytes v2 -- a real retrain")
    status = store.ensure_diagnosis_model_backed_up(model_file)

    assert status.uploaded_this_call is True
    assert status.verified is True
    assert status.local_sha256 == hashlib.sha256(b"fake model bytes v2 -- a real retrain").hexdigest()


def test_a_missing_local_file_is_reported_honestly_not_crashed_on(tmp_path, store):
    status = store.ensure_diagnosis_model_backed_up(tmp_path / "does-not-exist.joblib")

    assert status.uploaded_this_call is False
    assert status.verified is False
    assert "does not exist" in status.detail


def test_round_trip_mismatch_is_detected_if_the_stored_bytes_are_tampered_with(tmp_path, store):
    model_file = tmp_path / "model.joblib"
    model_file.write_bytes(b"original bytes")
    store.ensure_diagnosis_model_backed_up(model_file)

    # Simulate real-world corruption/tampering of the stored object
    # without going through this module's own API -- directly mutating
    # the emulator's on-disk object file, the same way a test might
    # corrupt a real S3 object out-of-band to prove a checksum actually
    # gets checked rather than just trusted blindly.
    stored_object_path = (
        store._storage._objects_dir("test-diagnosis-models") / "model.joblib"
    )
    stored_object_path.write_bytes(b"corrupted!!")

    status = store.ensure_diagnosis_model_backed_up(model_file)

    # The local file itself never changed, so this call uploads nothing
    # new (its locally-cached expectation of the stored hash still
    # matches) -- but the round-trip verification must catch the
    # mismatch between what's really stored and what the local SHA-256
    # record expects.
    assert status.uploaded_this_call is False
    assert status.verified is False
    assert "mismatch" in status.detail.lower()


def test_two_different_keys_in_the_same_bucket_do_not_clobber_each_other(tmp_path, store):
    model_a = tmp_path / "logistic_regression.joblib"
    model_b = tmp_path / "random_forest.joblib"
    model_a.write_bytes(b"logreg bytes")
    model_b.write_bytes(b"rf bytes, much bigger and different")

    status_a = store.ensure_diagnosis_model_backed_up(model_a)
    status_b = store.ensure_diagnosis_model_backed_up(model_b)

    assert status_a.verified is True
    assert status_b.verified is True
    assert status_a.local_sha256 != status_b.local_sha256

    # Re-backing-up model_a after model_b was added must not report a
    # spurious re-upload -- proves per-key hash tracking, not a single
    # shared "last uploaded" hash.
    repeat_a = store.ensure_diagnosis_model_backed_up(model_a)
    assert repeat_a.uploaded_this_call is False


def test_resolve_diagnosis_model_local_path_with_an_explicit_name_does_not_touch_project_01():
    path = resolve_diagnosis_model_local_path(model_name="logistic_regression")
    assert path.name == "logistic_regression.joblib"
    assert path.parts[-3:-1] == ("01-classical-ml-pipeline", "models")


def test_resolve_diagnosis_model_local_path_default_resolves_a_real_existing_file():
    # No explicit model_name -> resolves via Project 01's own experiment
    # tracker (capstone_component_versions.resolve_diagnosis_model_artifact),
    # the same real resolution `CapstoneGraphDeps.__post_init__` performs.
    # This only asserts the resolved path is one of Project 01's two real,
    # already-trained model files (not a specific one), since which model
    # is "best" can depend on which seed a prior test run last logged --
    # see PROGRESS.md's own documented note on this exact nondeterminism.
    path = resolve_diagnosis_model_local_path()
    assert path.name in ("logistic_regression.joblib", "random_forest.joblib")
    assert path.is_file()
