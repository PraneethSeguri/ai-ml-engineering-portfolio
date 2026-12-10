"""
Experiment tracking & reproducibility (Milestone 5).

MLflow was checked first (per the project's standing "check what's actually
available before assuming" discipline) and is **not installed**, and this
account's Bash network access is off, so `pip install mlflow` is refused the
same way FastAPI was refused for Milestone 3. Rather than describe an MLflow
integration that can't actually be run and verified here, this module builds
a small, real, local run-tracking store using only the Python standard
library (`sqlite3` + `json`) — the same "structured run metadata (params,
metrics, git commit hash) for every training run" that MLflow would give,
just hand-rolled and fully testable in this environment.

Design, so a future session can swap in real MLflow without redoing this:
- `ExperimentTracker` is a small, self-contained class with a narrow surface
  (`log_run`, `get_runs`, `get_best_run`) that mirrors MLflow's core ideas
  (a run = params + metrics + a bit of metadata, queryable afterward).
- The SQLite DB is the durable, queryable store (what you'd query to answer
  "what was my best ROC-AUC across all runs"). A JSONL file is written
  alongside it purely as a human-readable, git-diffable append log (what
  you'd `tail` or `cat` to eyeball recent runs without opening a DB).
- Every run captures the git commit hash it was produced at, so a metric can
  always be traced back to the exact code that produced it — the whole
  point of reproducibility tracking.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "reports" / "experiments.db"
DEFAULT_JSONL_PATH = PROJECT_ROOT / "reports" / "experiments.jsonl"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    git_commit TEXT NOT NULL,
    random_state INTEGER NOT NULL,
    dataset TEXT NOT NULL,
    n_samples INTEGER NOT NULL,
    train_size INTEGER NOT NULL,
    val_size INTEGER NOT NULL,
    test_size INTEGER NOT NULL,
    params_json TEXT NOT NULL,
    metrics_json TEXT NOT NULL,
    best_model TEXT NOT NULL,
    best_roc_auc REAL NOT NULL
);
"""

REQUIRED_REPORT_FIELDS = (
    "dataset",
    "n_samples",
    "train_size",
    "val_size",
    "test_size",
    "results",
    "best_model",
)


class ExperimentTrackingError(ValueError):
    """Raised when a run cannot be logged because the report is malformed."""


@dataclass
class Run:
    run_id: str
    timestamp: str
    git_commit: str
    random_state: int
    dataset: str
    n_samples: int
    train_size: int
    val_size: int
    test_size: int
    params: dict[str, Any]
    metrics: dict[str, Any]
    best_model: str
    best_roc_auc: float

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Run:
        return cls(
            run_id=row["run_id"],
            timestamp=row["timestamp"],
            git_commit=row["git_commit"],
            random_state=row["random_state"],
            dataset=row["dataset"],
            n_samples=row["n_samples"],
            train_size=row["train_size"],
            val_size=row["val_size"],
            test_size=row["test_size"],
            params=json.loads(row["params_json"]),
            metrics=json.loads(row["metrics_json"]),
            best_model=row["best_model"],
            best_roc_auc=row["best_roc_auc"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "git_commit": self.git_commit,
            "random_state": self.random_state,
            "dataset": self.dataset,
            "n_samples": self.n_samples,
            "train_size": self.train_size,
            "val_size": self.val_size,
            "test_size": self.test_size,
            "params": self.params,
            "metrics": self.metrics,
            "best_model": self.best_model,
            "best_roc_auc": self.best_roc_auc,
        }


def get_git_commit_hash(cwd: Path | None = None) -> str:
    """Best-effort current git commit hash; 'unknown' if unavailable.

    Never raises — a tracking concern should never be able to crash a
    training run just because, say, this is being run outside a git repo.
    """
    try:
        # noqa: S607 — intentional: this relies on whatever `git` is first on
        # PATH (matches how every other script/CI runner in this repo invokes
        # git), not an attacker-controlled or relative path; a literal,
        # hardcoded argument list, no shell, no user input reaches this call.
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            cwd=str(cwd or PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        commit = out.stdout.strip()
        return commit if commit else "unknown"
    except Exception:
        return "unknown"


class ExperimentTracker:
    """A tiny local run-tracking store backed by SQLite, mirrored to JSONL."""

    def __init__(
        self,
        db_path: Path | str = DEFAULT_DB_PATH,
        jsonl_path: Path | str | None = DEFAULT_JSONL_PATH,
    ) -> None:
        self.db_path = Path(db_path)
        self.jsonl_path = Path(jsonl_path) if jsonl_path is not None else None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def log_run(
        self,
        report: dict[str, Any],
        random_state: int,
        params: dict[str, Any] | None = None,
        git_commit: str | None = None,
    ) -> Run:
        """Log one training run (one call to `run_pipeline`) as a new row.

        `report` is the dict `run_pipeline()` already returns/writes to
        `results.json` — this function doesn't require any new shape from
        the pipeline, it just also records it durably and queryably.
        """
        missing = [f for f in REQUIRED_REPORT_FIELDS if f not in report]
        if missing:
            raise ExperimentTrackingError(
                f"report is missing required field(s): {missing}"
            )
        if not isinstance(report["results"], list) or not report["results"]:
            raise ExperimentTrackingError("report['results'] must be a non-empty list")

        best_result = next(
            (r for r in report["results"] if r.get("model_name") == report["best_model"]),
            None,
        )
        if best_result is None:
            raise ExperimentTrackingError(
                f"best_model {report['best_model']!r} not found in report['results']"
            )

        run = Run(
            run_id=str(uuid.uuid4()),
            timestamp=datetime.now(UTC).isoformat(),
            git_commit=git_commit if git_commit is not None else get_git_commit_hash(),
            random_state=random_state,
            dataset=report["dataset"],
            n_samples=report["n_samples"],
            train_size=report["train_size"],
            val_size=report["val_size"],
            test_size=report["test_size"],
            params=params or {},
            metrics={r["model_name"]: r for r in report["results"]},
            best_model=report["best_model"],
            best_roc_auc=float(best_result["roc_auc"]),
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, timestamp, git_commit, random_state, dataset,
                    n_samples, train_size, val_size, test_size,
                    params_json, metrics_json, best_model, best_roc_auc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.timestamp,
                    run.git_commit,
                    run.random_state,
                    run.dataset,
                    run.n_samples,
                    run.train_size,
                    run.val_size,
                    run.test_size,
                    json.dumps(run.params),
                    json.dumps(run.metrics),
                    run.best_model,
                    run.best_roc_auc,
                ),
            )

        if self.jsonl_path is not None:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.jsonl_path, "a") as f:
                f.write(json.dumps(run.to_dict()) + "\n")

        return run

    def get_runs(self, limit: int | None = None) -> list[Run]:
        query = "SELECT * FROM runs ORDER BY timestamp DESC"
        if limit is not None:
            query += f" LIMIT {int(limit)}"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [Run.from_row(r) for r in rows]

    def get_best_run(self, metric: str = "best_roc_auc") -> Run | None:
        if metric != "best_roc_auc":
            raise ValueError("only 'best_roc_auc' is supported as a ranking metric today")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM runs ORDER BY best_roc_auc DESC LIMIT 1"
            ).fetchone()
        return Run.from_row(row) if row is not None else None

    def count_runs(self) -> int:
        with self._connect() as conn:
            (n,) = conn.execute("SELECT COUNT(*) FROM runs").fetchone()
        return int(n)
