"""Milestone 52 -- extends Milestone 39's registry pattern
(`ModelVersionRegistry`, already used by `capstone_graph.py` for the RAG
`answer_generator` and the agent/planning layer's `decomposer_openers`
components) to cover this project's **third** real dependency: the
classification model `DiagnosisTool` (Milestone 50) serves.

**The real gap this closes.** `DiagnosisTool.__init__` calls Project 01's
`service.app.create_app()` directly -- which, in turn, `joblib.load()`s
whichever trained model file (`models/random_forest.joblib` or
`models/logistic_regression.joblib`) Project 01's own Milestone 2 training
run last persisted to disk. That model is real and genuinely versioned
*on disk*, but, unlike `answer_generator`/`decomposer_openers`, it was
never *registered* anywhere -- there is no queryable record of which
trained-model run is currently backing a served diagnosis, the way
`ModelVersionRegistry.resolve()` already answers that question for the
other two components. A real MLOps model registry's whole point is this
exact traceability: "which trained artifact is currently serving traffic,
and what run produced it."

**What this module deliberately does NOT do:** it does not change how
`DiagnosisTool` loads its model. Rewiring Project 01's own Flask app to
accept a registry-resolved model handle instead of loading straight from
disk at startup would be a real, separate refactor of Project 01's
serving path -- out of scope for an MLOps *versioning + logging + run
metadata* pass over the capstone, and risks destabilizing Project 01's
own already-tested `/predict` contract for no capstone-level benefit.
Instead, this module registers a `diagnosis_model` **version record**
resolved from Project 01's own Milestone 5 `ExperimentTracker` (its
`get_best_run()` -- the exact run whose `best_model`/`best_roc_auc`
describes the trained artifact Project 01's training pipeline considers
best, and by convention the one its persisted `.joblib` files reflect).
That gives the capstone an honest, queryable provenance record --
`component_versions["diagnosis_model"]` in every `CapstoneRunTracker` row
(see `capstone_run_tracker.py`) points at a real experiment run id, which
in turn carries a real git commit hash -- without touching Project 01's
serving internals at all.

**If Project 01's experiment tracker has no logged runs yet** (a fresh
checkout that never ran its training pipeline/test suite), there is
nothing real to resolve. Rather than invent a version id, this module
registers an honest, explicitly-labeled fallback version
(`"unresolved"`) so the registry still has *something* to serve from
--the same "never let a bookkeeping concern crash a real call" posture
`get_git_commit_hash()` takes for an unreachable `git` binary.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"
_M28_ROOT = _PORTFOLIO_ROOT / "28-model-prompt-registry"

for _p in (_M01_ROOT / "src", _M28_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from component_versions import build_default_registry  # noqa: E402
from experiment_tracking import ExperimentTracker  # noqa: E402
from registry import ModelVersionRegistry  # noqa: E402
from versioned_components import (  # noqa: E402
    ANSWER_GENERATOR_COMPONENT,
    DECOMPOSER_OPENERS_COMPONENT,
)

DIAGNOSIS_MODEL_COMPONENT = "diagnosis_model"

# The explicitly-labeled fallback used when Project 01's experiment
# tracker has no logged runs yet -- see module docstring.
_UNRESOLVED_VERSION_ID = "unresolved"
_UNRESOLVED_ARTIFACT = {
    "model_name": None,
    "best_roc_auc": None,
    "run_id": None,
    "git_commit": "unknown",
    "note": (
        "Project 01's ExperimentTracker had no logged runs when this registry "
        "was built -- run Project 01's pipeline/test suite at least once to "
        "populate a real version record."
    ),
}


def resolve_diagnosis_model_artifact(tracker: ExperimentTracker | None = None) -> dict:
    """Resolves the real artifact metadata for `DIAGNOSIS_MODEL_COMPONENT`
    from Project 01's own `ExperimentTracker.get_best_run()` (Milestone 5),
    or the documented fallback if it has no logged runs. A fresh
    `ExperimentTracker()` (the real, on-disk default DB) is used unless a
    caller injects one -- e.g. a test that wants a tracker pointed at a
    `tmp_path` DB with a controlled set of runs."""
    tracker = tracker or ExperimentTracker()
    best = tracker.get_best_run()
    if best is None:
        return dict(_UNRESOLVED_ARTIFACT)
    return {
        "model_name": best.best_model,
        "best_roc_auc": best.best_roc_auc,
        "run_id": best.run_id,
        "git_commit": best.git_commit,
        "note": "Resolved from Project 01's ExperimentTracker.get_best_run() (Milestone 5).",
    }


def build_capstone_registry(tracker: ExperimentTracker | None = None) -> ModelVersionRegistry:
    """Builds the single `ModelVersionRegistry` this project resolves all
    three of its versioned components from: Milestone 28's
    `answer_generator`/`decomposer_openers` (unchanged, reused byte-for-
    byte via `build_default_registry()`) plus this module's new
    `diagnosis_model`. Each call returns a brand-new registry -- the same
    "build fresh, don't share mutable global state" discipline
    `build_default_registry()` itself documents."""
    registry = build_default_registry()

    artifact = resolve_diagnosis_model_artifact(tracker)
    version_id = artifact["run_id"] or _UNRESOLVED_VERSION_ID
    model_name = artifact["model_name"] or "unknown"
    registry.register(
        DIAGNOSIS_MODEL_COMPONENT,
        version_id,
        artifact,
        description=(
            f"Project 01's best-performing trained model ({model_name}), resolved "
            "from its own experiment tracker's best logged run by ROC-AUC."
        ),
        activate=True,
    )
    return registry


def resolve_active_component_versions(registry: ModelVersionRegistry) -> dict[str, str]:
    """Snapshots the currently-active version id for every component this
    project's capstone graph depends on -- what `CapstoneGraphDeps`
    attaches to every `CapstoneRunTracker` row as `component_versions`, so
    a run's full MLOps provenance (which RAG answer-generator tuning,
    which decomposer word list, which trained diagnosis model) is
    reconstructable from the run log alone, without needing the live
    registry object that produced it."""
    return {
        component: registry.get_active_version_id(component)
        for component in (
            ANSWER_GENERATOR_COMPONENT,
            DECOMPOSER_OPENERS_COMPONENT,
            DIAGNOSIS_MODEL_COMPONENT,
        )
    }
