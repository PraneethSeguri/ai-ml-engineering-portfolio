"""Milestone 52 -- the capstone's own run-metadata tracker, extending
Milestone 5's `ExperimentTracker` pattern (`projects/01-classical-ml-
pipeline/src/experiment_tracking.py`) from "one row per *training* run"
to "one row per *served turn*."

**The real gap this closes.** Milestones 47-51 built a fully-wired,
multi-tool, security-gated capstone graph with rich *per-turn* tracing
(Milestone 27/38's `Tracer`, already wired into every node in
`capstone_graph.py`) -- but `Tracer.events` lives only in memory, scoped to
one `CapstoneGraphDeps` instance, and is never written anywhere durable.
Once a process exits, every trace it ever produced is gone. That is fine
for the detailed, step-by-step "what exactly happened on *this* call"
question `Tracer` answers, but it cannot answer the MLOps questions a real
served model/agent needs to answer across *many* calls over time: how many
turns have been served, what fraction got blocked by the security gate,
what fraction of real tool calls failed, which component versions were
active when a given turn ran, and how latency trends as routes/tools
change. Milestone 5 already solved exactly this shape of problem for
*training* runs (structured, durable, queryable metadata keyed by a run
id, including a real git commit hash for reproducibility); this module
applies that same shape to *serving* runs.

**Design, deliberately mirroring `experiment_tracking.py`'s own choices:**
- SQLite (`reports/capstone_runs.db`) is the durable, queryable store;
  a JSONL mirror (`reports/capstone_runs.jsonl`) is a human-readable,
  git-diffable append log of the same rows, for the same reason Milestone
  5 keeps both: a DB to query, a JSONL to `tail`/`cat`/`diff` in review.
- Every run's `git_commit` is captured the same way (`git rev-parse HEAD`,
  non-throwing, `"unknown"` fallback) -- a served turn's behavior is just
  as traceable to an exact commit as a training run's metrics are.
- `log_run()` validates the report's shape first and raises
  `CapstoneRunTrackingError` (named, and structured, the same way
  `ExperimentTrackingError` is) on a malformed report, rather than
  writing a partial/inconsistent row.
- Thread-safety is intentionally out of scope, the same documented
  non-goal `ModelVersionRegistry`/`ExperimentTracker` already state: a
  single-process tracker used by one capstone graph instance at a time.

**What's genuinely different from a training run (and why):** a served
turn has no "metrics" in the ROC-AUC sense -- what it has instead is
*security and tool-health* outcomes (`blocked`, `tool_ok`), *routing*
metadata (`route`), *latency*, and a snapshot of which versioned
components (Milestone 39's registry, extended in
`capstone_component_versions.py`) were active when it ran. `ok` is
computed, not supplied: a turn is "ok" iff it was not blocked by the
security gate *and* (if it called a tool directly) that tool call itself
succeeded -- a blocked turn is not counted as a tool failure (the security
gate did exactly its job), and a turn whose tool call failed is not
silently counted as fine.
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "reports" / "capstone_runs.db"
DEFAULT_JSONL_PATH = PROJECT_ROOT / "reports" / "capstone_runs.jsonl"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    git_commit TEXT NOT NULL,
    route TEXT,
    blocked INTEGER NOT NULL,
    block_reason TEXT,
    tool_ok INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    input_risk_level TEXT,
    output_risk_level TEXT,
    component_versions_json TEXT NOT NULL,
    latency_ms REAL NOT NULL,
    reply_length INTEGER NOT NULL
);
"""

# Only these three are required of a caller's report -- everything else
# this module needs (timestamp, git_commit, run_id, the derived `ok`) is
# computed here, the same "caller supplies the facts, tracker derives the
# bookkeeping" split `ExperimentTracker.log_run` uses for `git_commit`/
# `timestamp`/`run_id`.
REQUIRED_REPORT_FIELDS = ("route", "blocked", "tool_ok")


class CapstoneRunTrackingError(ValueError):
    """Raised when a run cannot be logged because the report is malformed."""


@dataclass
class Run:
    run_id: str
    timestamp: str
    git_commit: str
    route: str | None
    blocked: bool
    block_reason: str | None
    tool_ok: bool
    ok: bool
    input_risk_level: str | None
    output_risk_level: str | None
    component_versions: dict[str, str]
    latency_ms: float
    reply_length: int

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Run:
        return cls(
            run_id=row["run_id"],
            timestamp=row["timestamp"],
            git_commit=row["git_commit"],
            route=row["route"],
            blocked=bool(row["blocked"]),
            block_reason=row["block_reason"],
            tool_ok=bool(row["tool_ok"]),
            ok=bool(row["ok"]),
            input_risk_level=row["input_risk_level"],
            output_risk_level=row["output_risk_level"],
            component_versions=json.loads(row["component_versions_json"]),
            latency_ms=row["latency_ms"],
            reply_length=row["reply_length"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "timestamp": self.timestamp,
            "git_commit": self.git_commit,
            "route": self.route,
            "blocked": self.blocked,
            "block_reason": self.block_reason,
            "tool_ok": self.tool_ok,
            "ok": self.ok,
            "input_risk_level": self.input_risk_level,
            "output_risk_level": self.output_risk_level,
            "component_versions": self.component_versions,
            "latency_ms": self.latency_ms,
            "reply_length": self.reply_length,
        }


def get_git_commit_hash(cwd: Path | None = None) -> str:
    """Best-effort current git commit hash; `"unknown"` if unavailable.

    Byte-for-byte the same best-effort, non-raising contract as Milestone
    5's own `experiment_tracking.get_git_commit_hash` (duplicated here
    rather than imported across projects, the same way Milestone 5's own
    module is a self-contained, dependency-free unit other projects' tests
    construct directly rather than reach into -- a one-function duplicate
    is cheaper and more robust than adding this project's third
    cross-project `sys.path` dependency for a four-line subprocess call).
    """
    try:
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


class CapstoneRunTracker:
    """A tiny local run-metadata store for served capstone turns, backed
    by SQLite and mirrored to JSONL -- see module docstring."""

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
        git_commit: str | None = None,
    ) -> Run:
        """Log one served turn as a new row.

        `report` must contain `route`, `blocked`, and `tool_ok`. Optional
        keys: `block_reason`, `input_risk_level`, `output_risk_level`,
        `component_versions` (a `{component: version}` dict), `latency_ms`,
        `reply_length`. `ok` is always derived here (never taken from the
        caller) as `(not blocked) and tool_ok` -- see module docstring for
        why a blocked turn is not itself counted as a tool failure.
        """
        missing = [f for f in REQUIRED_REPORT_FIELDS if f not in report]
        if missing:
            raise CapstoneRunTrackingError(
                f"report is missing required field(s): {missing}"
            )

        blocked = bool(report["blocked"])
        tool_ok = bool(report["tool_ok"])
        component_versions = dict(report.get("component_versions") or {})

        run = Run(
            run_id=str(uuid.uuid4()),
            timestamp=datetime.now(UTC).isoformat(),
            git_commit=git_commit if git_commit is not None else get_git_commit_hash(),
            route=report["route"],
            blocked=blocked,
            block_reason=report.get("block_reason"),
            tool_ok=tool_ok,
            ok=(not blocked) and tool_ok,
            input_risk_level=report.get("input_risk_level"),
            output_risk_level=report.get("output_risk_level"),
            component_versions=component_versions,
            latency_ms=float(report.get("latency_ms", 0.0)),
            reply_length=int(report.get("reply_length", 0)),
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, timestamp, git_commit, route, blocked, block_reason,
                    tool_ok, ok, input_risk_level, output_risk_level,
                    component_versions_json, latency_ms, reply_length
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.run_id,
                    run.timestamp,
                    run.git_commit,
                    run.route,
                    int(run.blocked),
                    run.block_reason,
                    int(run.tool_ok),
                    int(run.ok),
                    run.input_risk_level,
                    run.output_risk_level,
                    json.dumps(run.component_versions),
                    run.latency_ms,
                    run.reply_length,
                ),
            )

        if self.jsonl_path is not None:
            with open(self.jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(run.to_dict()) + "\n")

        return run

    def get_runs(self, limit: int | None = None) -> list[Run]:
        query = "SELECT * FROM runs ORDER BY timestamp DESC"
        if limit is not None:
            query += f" LIMIT {int(limit)}"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [Run.from_row(r) for r in rows]

    def get_runs_by_route(self, route: str) -> list[Run]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE route = ? ORDER BY timestamp DESC", (route,)
            ).fetchall()
        return [Run.from_row(r) for r in rows]

    def count_runs(self) -> int:
        with self._connect() as conn:
            (n,) = conn.execute("SELECT COUNT(*) FROM runs").fetchone()
        return int(n)

    def error_rate(self) -> float | None:
        """Fraction of logged runs where `ok` is `False`. `None` if no
        runs have been logged yet (an undefined rate, not `0.0`, so a
        caller/dashboard can distinguish "no data" from "perfectly
        healthy")."""
        total = self.count_runs()
        if total == 0:
            return None
        with self._connect() as conn:
            (n_bad,) = conn.execute("SELECT COUNT(*) FROM runs WHERE ok = 0").fetchone()
        return n_bad / total

    def blocked_rate(self) -> float | None:
        """Fraction of logged runs the security gate blocked. `None` if
        no runs have been logged yet (same reasoning as `error_rate`)."""
        total = self.count_runs()
        if total == 0:
            return None
        with self._connect() as conn:
            (n_blocked,) = conn.execute("SELECT COUNT(*) FROM runs WHERE blocked = 1").fetchone()
        return n_blocked / total

    def summary(self) -> dict[str, Any]:
        """A small, human-readable rollup -- the kind of thing a real
        MLOps dashboard's "service health" tile would show."""
        total = self.count_runs()
        with self._connect() as conn:
            route_rows = conn.execute(
                "SELECT route, COUNT(*) AS n FROM runs GROUP BY route"
            ).fetchall()
            (avg_latency,) = conn.execute(
                "SELECT AVG(latency_ms) FROM runs"
            ).fetchone()
        return {
            "total_runs": total,
            "error_rate": self.error_rate(),
            "blocked_rate": self.blocked_rate(),
            "avg_latency_ms": avg_latency,
            "runs_by_route": {row["route"]: row["n"] for row in route_rows},
        }


if __name__ == "__main__":  # pragma: no cover - manual inspection helper
    tracker = CapstoneRunTracker()
    print(json.dumps(tracker.summary(), indent=2, default=str))
    sys.exit(0)
