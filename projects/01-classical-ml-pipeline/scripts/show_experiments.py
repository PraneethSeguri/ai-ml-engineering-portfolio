#!/usr/bin/env python3
"""
Print the real run history logged by Milestone 5's experiment tracker.

Usage (from `projects/01-classical-ml-pipeline/`):
    python3 scripts/show_experiments.py
    python3 scripts/show_experiments.py --best-only
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.experiment_tracking import ExperimentTracker  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--best-only", action="store_true", help="show only the best run by ROC-AUC"
    )
    args = parser.parse_args()

    tracker = ExperimentTracker()
    total = tracker.count_runs()
    print(f"Total tracked runs: {total}\n")

    if total == 0:
        print("No runs logged yet. Run `python3 -m src.pipeline` to log one.")
        return

    if args.best_only:
        best = tracker.get_best_run()
        runs = [best] if best else []
    else:
        runs = tracker.get_runs()

    header = f"{'timestamp':26} {'git_commit':10} {'seed':>6} {'best_model':20} {'roc_auc':>9} params"
    print(header)
    print("-" * len(header))
    for r in runs:
        print(
            f"{r.timestamp:26} {r.git_commit[:10]:10} {r.random_state:>6} "
            f"{r.best_model:20} {r.best_roc_auc:>9.4f} {r.params}"
        )


if __name__ == "__main__":
    main()
