"""Milestone 35: small, dependency-free helpers for measuring the *real*
end-to-end latency of the agent-calls-real-RAG-API path, and for reading
back which tool (if any) the agent actually used for a given turn.

The roadmap item for this milestone explicitly calls for "an agent that
uses the Phase 2 RAG pipeline as one of its tools, tested end-to-end" --
Milestones 31-34 already built the "uses it as one of its tools" part (see
this project's README for the honest accounting). The part that's
genuinely new here is treating the *integration itself* -- its latency
shape and its tool-selection correctness -- as a first-class, measured
subject, with real numbers from real runs, not estimates. This module is
the measurement plumbing for that; `tests/test_agent_rag_integration_e2e.py`
and `scripts/run_integration_benchmark.py` are what use it.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TimedResult:
    """The result of one real, wall-clock-timed call."""

    value: Any
    elapsed_seconds: float


def timed_call[T](fn: Callable[[], T]) -> TimedResult:
    """Run `fn()` once and return its result plus real elapsed wall-clock
    time (`time.perf_counter`, a monotonic clock meant for exactly this --
    not `time.time()`, which can jump backward on a clock adjustment)."""
    start = time.perf_counter()
    value = fn()
    elapsed = time.perf_counter() - start
    return TimedResult(value=value, elapsed_seconds=elapsed)


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile of `values` (0 <= pct <= 100). Deliberately
    simple (sort + index, no interpolation) -- this is for a small local
    benchmark report, not a statistics library, and nearest-rank is easy to
    hand-verify against the sorted list in a test.

    Uses `math.ceil`, not `round`, to turn the fractional rank into an
    index: Python's `round()` is round-half-to-even ("banker's rounding"),
    so `round(2.5)` is `2`, not `3` -- for `percentile([10,20,30,40,50],
    50)`, that silently produces rank 2 (`20.0`) instead of the textbook
    nearest-rank answer, rank 3 (`30.0`). `math.ceil` matches the standard
    nearest-rank definition instead and is what this module's own tests
    hand-verify against.
    """
    if not values:
        raise ValueError("percentile() requires at least one value")
    if not 0 <= pct <= 100:
        raise ValueError(f"pct must be in [0, 100], got {pct}")
    ordered = sorted(values)
    if pct == 0:
        return ordered[0]
    rank = max(1, math.ceil((pct / 100) * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def summarize_latencies(elapsed_seconds: list[float]) -> dict[str, float | int]:
    """Real summary stats (count/min/mean/p50/p95/max) over a list of real
    per-call elapsed times, in seconds. Raises on an empty list rather than
    silently returning zeros -- a benchmark category with zero samples is a
    bug in the benchmark, not a legitimate "0.0s" result.
    """
    if not elapsed_seconds:
        raise ValueError("summarize_latencies() requires at least one sample")
    return {
        "count": len(elapsed_seconds),
        "min_s": round(min(elapsed_seconds), 6),
        "mean_s": round(sum(elapsed_seconds) / len(elapsed_seconds), 6),
        "p50_s": round(percentile(elapsed_seconds, 50), 6),
        "p95_s": round(percentile(elapsed_seconds, 95), 6),
        "max_s": round(max(elapsed_seconds), 6),
    }


def actual_tool_used(final_state: dict[str, Any]) -> str:
    """Given the final state dict returned by `recovery_graph.run()`,
    return the real name of the tool the agent actually invoked for that
    turn, or the literal string `"direct_reply"` if the planner answered
    without calling any tool at all. This reads the graph's own recorded
    `tool_name`/`plan` fields -- it does not re-derive routing logic itself,
    so it can never silently drift from what the graph actually did.
    """
    plan = final_state.get("plan")
    tool_name = final_state.get("tool_name")
    if tool_name:
        return tool_name
    # Defensive fallback: a DirectReply plan with no tool_name is the only
    # other case `plan_node` produces (see `recovery_graph.py`).
    if plan is not None and getattr(plan, "text", None) is not None:
        return "direct_reply"
    return "direct_reply"
