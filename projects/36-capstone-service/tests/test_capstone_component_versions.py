"""Milestone 52 -- unit tests for `capstone_component_versions.py`: the
new `diagnosis_model` registry component, and the snapshot helper
`record_run_node` uses for every run's `component_versions` field.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_access import ModelVersionRegistry  # noqa: E402
from capstone_component_versions import (  # noqa: E402
    _UNRESOLVED_ARTIFACT,
    _UNRESOLVED_VERSION_ID,
    DIAGNOSIS_MODEL_COMPONENT,
    build_capstone_registry,
    resolve_active_component_versions,
    resolve_diagnosis_model_artifact,
)
from experiment_tracking import ExperimentTracker  # noqa: E402
from versioned_components import (  # noqa: E402
    ANSWER_GENERATOR_COMPONENT,
    DECOMPOSER_OPENERS_COMPONENT,
)


def _tracker_with_one_run(tmp_path, *, best_model="random_forest", best_roc_auc=0.999):
    """A tiny, real `ExperimentTracker` (Milestone 5) pre-loaded with one
    real run, so these tests never depend on whatever happens to already
    be in Project 01's own on-disk `reports/experiments.db`."""
    tracker = ExperimentTracker(db_path=tmp_path / "exp.db", jsonl_path=tmp_path / "exp.jsonl")
    report = {
        "dataset": "breast_cancer_wisconsin (sklearn built-in)",
        "n_samples": 569,
        "train_size": 398,
        "val_size": 57,
        "test_size": 114,
        "results": [{"model_name": best_model, "roc_auc": best_roc_auc}],
        "best_model": best_model,
    }
    tracker.log_run(report, random_state=42)
    return tracker


def test_resolve_diagnosis_model_artifact_uses_the_best_logged_run(tmp_path):
    tracker = _tracker_with_one_run(tmp_path, best_model="random_forest", best_roc_auc=0.9996)

    artifact = resolve_diagnosis_model_artifact(tracker)

    assert artifact["model_name"] == "random_forest"
    assert artifact["best_roc_auc"] == 0.9996
    assert artifact["run_id"] is not None
    assert artifact["git_commit"] != "unknown"


def test_resolve_diagnosis_model_artifact_falls_back_when_tracker_is_empty(tmp_path):
    empty_tracker = ExperimentTracker(db_path=tmp_path / "empty.db", jsonl_path=tmp_path / "empty.jsonl")

    artifact = resolve_diagnosis_model_artifact(empty_tracker)

    assert artifact == _UNRESOLVED_ARTIFACT


def test_build_capstone_registry_registers_diagnosis_model_as_active(tmp_path):
    tracker = _tracker_with_one_run(tmp_path, best_model="logistic_regression", best_roc_auc=0.987)

    registry = build_capstone_registry(tracker)

    assert isinstance(registry, ModelVersionRegistry)
    active = registry.resolve(DIAGNOSIS_MODEL_COMPONENT)
    assert active.artifact["model_name"] == "logistic_regression"
    assert active.artifact["best_roc_auc"] == 0.987


def test_build_capstone_registry_falls_back_to_unresolved_version_id(tmp_path):
    empty_tracker = ExperimentTracker(db_path=tmp_path / "empty.db", jsonl_path=tmp_path / "empty.jsonl")

    registry = build_capstone_registry(empty_tracker)

    active = registry.resolve(DIAGNOSIS_MODEL_COMPONENT)
    assert active.version == _UNRESOLVED_VERSION_ID


def test_build_capstone_registry_still_has_milestone_28s_two_components(tmp_path):
    """Extending the registry must not drop or change what Milestone 28
    already registered -- `answer_generator`/`decomposer_openers` keep
    their own real `v1`/`v2` versions and active pointers unchanged."""
    tracker = _tracker_with_one_run(tmp_path)
    registry = build_capstone_registry(tracker)

    assert registry.list_versions(ANSWER_GENERATOR_COMPONENT) == ("v1", "v2")
    assert registry.get_active_version_id(ANSWER_GENERATOR_COMPONENT) == "v1"
    assert registry.list_versions(DECOMPOSER_OPENERS_COMPONENT) == ("v1", "v2")
    assert registry.get_active_version_id(DECOMPOSER_OPENERS_COMPONENT) == "v1"


def test_each_call_builds_a_fresh_registry_not_a_shared_one(tmp_path):
    tracker = _tracker_with_one_run(tmp_path)
    registry_a = build_capstone_registry(tracker)
    registry_b = build_capstone_registry(tracker)

    assert registry_a is not registry_b
    registry_a.set_active(DIAGNOSIS_MODEL_COMPONENT, registry_a.get_active_version_id(DIAGNOSIS_MODEL_COMPONENT))
    # Mutating one registry's bookkeeping must never affect the other.
    assert registry_b.list_components() == registry_a.list_components()


def test_resolve_active_component_versions_snapshots_all_three_components(tmp_path):
    tracker = _tracker_with_one_run(tmp_path, best_model="random_forest", best_roc_auc=0.999)
    registry = build_capstone_registry(tracker)

    snapshot = resolve_active_component_versions(registry)

    assert set(snapshot) == {ANSWER_GENERATOR_COMPONENT, DECOMPOSER_OPENERS_COMPONENT, DIAGNOSIS_MODEL_COMPONENT}
    assert snapshot[ANSWER_GENERATOR_COMPONENT] == "v1"
    assert snapshot[DECOMPOSER_OPENERS_COMPONENT] == "v1"
    assert snapshot[DIAGNOSIS_MODEL_COMPONENT] == registry.get_active_version_id(DIAGNOSIS_MODEL_COMPONENT)
