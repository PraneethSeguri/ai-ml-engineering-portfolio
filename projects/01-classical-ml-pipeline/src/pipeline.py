"""
End-to-end pipeline glue: data -> features -> model -> evaluation.

Running this module as a script reproduces the whole project from scratch
and writes a JSON report + saves the best model to disk. This is also what
the daily automation calls to regenerate `reports/results.json`.
"""
from __future__ import annotations

import json
from pathlib import Path

import joblib

from . import data as data_mod
from . import data_validation as validation_mod
from . import evaluate as evaluate_mod
from . import experiment_tracking as tracking_mod
from . import features as features_mod
from . import train as train_mod

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_pipeline(
    random_state: int = 42,
    rf_n_estimators: int = 200,
    track: bool = True,
    tracker: tracking_mod.ExperimentTracker | None = None,
    validate: bool = True,
) -> dict:
    df = data_mod.load_raw_dataframe()

    if validate:
        # Validate the *raw* data (right columns, no nulls, numeric,
        # finite, physically sane ranges, valid target labels) before any
        # feature engineering runs. Catching a bad dataset here means a
        # malformed CSV/upstream-data-change fails loudly with a clear list
        # of what's wrong, instead of silently training a model on garbage
        # (or crashing deep inside sklearn with a confusing stack trace).
        validation_mod.validate_raw_dataframe(df).raise_if_invalid()

    df = features_mod.add_engineered_features(df)

    if validate:
        # The engineered ratio columns are *derived* (raw_a / raw_b), so
        # they can go non-finite even when every raw input was valid (e.g.
        # a pathological 0-valued denominator). This is a distinct check
        # from the raw-data one above, not a repeat of it.
        validation_mod.validate_engineered_dataframe(df).raise_if_invalid()

    splits = data_mod.split_dataset(df, target_col="diagnosis", random_state=random_state)

    scaler = features_mod.fit_scaler(splits["X_train"])
    X_train = features_mod.transform(scaler, splits["X_train"])
    # Note: splits["X_val"] is intentionally not scaled/transformed here —
    # this pipeline does not currently use a validation set for anything
    # beyond reporting its size below (model selection uses hyperparameter_search.py's
    # cross-validation instead). A linter (ruff F841) caught an earlier version of
    # this line that *did* scale it into an `X_val` variable which was then never
    # read anywhere — genuine dead code, removed here rather than kept "just in case".
    X_test = features_mod.transform(scaler, splits["X_test"])

    models = train_mod.train_all(
        X_train,
        splits["y_train"],
        rf_n_estimators=rf_n_estimators,
        random_state=random_state,
    )

    results = []
    for trained in models:
        result = evaluate_mod.evaluate_model(
            trained.name, trained.model, X_test, splits["y_test"]
        )
        results.append(result.to_dict())

    best = max(results, key=lambda r: r["roc_auc"])

    report = {
        "dataset": "breast_cancer_wisconsin (sklearn built-in)",
        "n_samples": int(len(df)),
        "n_features": int(X_train.shape[1]),
        "train_size": int(len(splits["X_train"])),
        "val_size": int(len(splits["X_val"])),
        "test_size": int(len(splits["X_test"])),
        "results": results,
        "best_model": best["model_name"],
    }

    reports_dir = PROJECT_ROOT / "reports"
    models_dir = PROJECT_ROOT / "models"
    reports_dir.mkdir(exist_ok=True)
    models_dir.mkdir(exist_ok=True)

    with open(reports_dir / "results.json", "w") as f:
        json.dump(report, f, indent=2)

    best_trained = next(m for m in models if m.name == best["model_name"])
    joblib.dump(
        {"model": best_trained.model, "scaler": scaler},
        models_dir / f"{best['model_name']}.joblib",
    )

    if track:
        active_tracker = tracker or tracking_mod.ExperimentTracker()
        active_tracker.log_run(
            report,
            random_state=random_state,
            params={"rf_n_estimators": rf_n_estimators},
        )

    return report


if __name__ == "__main__":
    report = run_pipeline()
    print(json.dumps(report, indent=2))
