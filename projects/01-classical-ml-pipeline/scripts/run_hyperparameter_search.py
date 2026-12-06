#!/usr/bin/env python3
"""
Milestone 6: run a real grid search + cross-validation hyperparameter tuning
pass on both of Project 01's models, print a before/after comparison against
the current hardcoded-hyperparameter baseline, and log both runs to the
Milestone 5 experiment tracker so the search's own results become part of
the same queryable run history.

Usage (from `projects/01-classical-ml-pipeline/`):
    python3 scripts/run_hyperparameter_search.py
    python3 scripts/run_hyperparameter_search.py --cv 5 --seed 42
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import data as data_mod  # noqa: E402
from src import evaluate as evaluate_mod  # noqa: E402
from src import experiment_tracking as tracking_mod  # noqa: E402
from src import features as features_mod  # noqa: E402
from src import hyperparameter_search as search_mod  # noqa: E402
from src import train as train_mod  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def run_baseline(splits, random_state: int) -> dict:
    """Reproduce the current (Milestone 2-5) hardcoded-hyperparameter models,
    scored the same way `src/pipeline.py` does: scaler fit once on X_train,
    applied to X_test. This is the "before" side of the comparison."""
    scaler = features_mod.fit_scaler(splits["X_train"])
    X_train = features_mod.transform(scaler, splits["X_train"])
    X_test = features_mod.transform(scaler, splits["X_test"])

    models = train_mod.train_all(X_train, splits["y_train"], random_state=random_state)
    results = {}
    for trained in models:
        result = evaluate_mod.evaluate_model(trained.name, trained.model, X_test, splits["y_test"])
        results[trained.name] = result.to_dict()
    return results


def build_tracker_report(df_len: int, n_features: int, splits, tuned: dict) -> dict:
    """Build a report dict shaped like `run_pipeline()`'s, so the existing
    `ExperimentTracker.log_run` can log this search's results with no
    changes to the tracker itself."""
    results = [tuned[name]["test_metrics"] for name in ("logistic_regression", "random_forest")]
    best = max(results, key=lambda r: r["roc_auc"])
    return {
        "dataset": "breast_cancer_wisconsin (sklearn built-in)",
        "n_samples": int(df_len),
        "n_features": int(n_features),
        "train_size": int(len(splits["X_train"])),
        "val_size": int(len(splits["X_val"])),
        "test_size": int(len(splits["X_test"])),
        "results": results,
        "best_model": best["model_name"],
    }


def print_comparison(baseline: dict, tuned: dict) -> None:
    header = f"{'model':22} {'metric':>10} {'before':>10} {'after':>10} {'delta':>10}"
    print(header)
    print("-" * len(header))
    for name in ("logistic_regression", "random_forest"):
        before = baseline[name]
        after = tuned[name]["test_metrics"]
        for metric in ("accuracy", "precision", "recall", "f1", "roc_auc"):
            b, a = before[metric], after[metric]
            print(f"{name:22} {metric:>10} {b:>10.4f} {a:>10.4f} {a - b:>+10.4f}")
        print()
    print("Best hyperparameters found:")
    for name in ("logistic_regression", "random_forest"):
        print(f"  {name}: {tuned[name]['best_params']} "
              f"(cv roc_auc={tuned[name]['best_cv_roc_auc']:.4f}, "
              f"{tuned[name]['n_candidates_tried']} candidates x "
              f"{tuned[name]['cv_folds']}-fold CV)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cv", type=int, default=5, help="number of CV folds (default: 5)")
    parser.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    parser.add_argument("--no-track", action="store_true", help="skip logging to the experiment tracker")
    args = parser.parse_args()

    df = data_mod.load_raw_dataframe()
    df = features_mod.add_engineered_features(df)
    splits = data_mod.split_dataset(df, target_col="diagnosis", random_state=args.seed)

    print(f"Running Milestone 6 hyperparameter search (cv={args.cv}, seed={args.seed})...\n")

    baseline = run_baseline(splits, random_state=args.seed)
    tuned = search_mod.run_hyperparameter_search(
        splits["X_train"],
        splits["y_train"],
        splits["X_test"],
        splits["y_test"],
        cv=args.cv,
        random_state=args.seed,
    )

    print_comparison(baseline, tuned)

    report = {
        "cv_folds": args.cv,
        "random_state": args.seed,
        "baseline": baseline,
        "tuned": tuned,
    }
    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    with open(reports_dir / "hyperparameter_search.json", "w") as f:
        json.dump(report, f, indent=2)
    print(f"\nFull before/after report written to {reports_dir / 'hyperparameter_search.json'}")

    if not args.no_track:
        tracker_report = build_tracker_report(
            df_len=len(df),
            n_features=splits["X_train"].shape[1],
            splits=splits,
            tuned=tuned,
        )
        tracker = tracking_mod.ExperimentTracker()
        run = tracker.log_run(
            tracker_report,
            random_state=args.seed,
            params={
                "search": "grid_search_cv",
                "cv_folds": args.cv,
                "logistic_regression_best_params": tuned["logistic_regression"]["best_params"],
                "random_forest_best_params": tuned["random_forest"]["best_params"],
            },
        )
        print(f"Logged tuned run to experiment tracker: run_id={run.run_id}")


if __name__ == "__main__":
    main()
