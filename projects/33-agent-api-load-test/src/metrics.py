"""Pure, deterministic latency/throughput math used by the load generator
and benchmark script. Kept dependency-free (no `requests`, no threads, no
sockets) specifically so it can be unit-tested against known, hand-computed
inputs rather than only observed through a real noisy HTTP run.
"""
from __future__ import annotations

import math
import statistics
from dataclasses import dataclass


@dataclass
class RequestOutcome:
    """One real HTTP call's result, as recorded by the load generator."""

    label: str
    latency_ms: float
    status_code: int
    ok: bool
    error: str | None = None


@dataclass
class LoadTestResult:
    """Aggregated statistics for one load-test run (one concurrency level,
    one workload). Every field here is computed from real `RequestOutcome`
    records -- nothing here is estimated or interpolated across runs."""

    label: str
    concurrency: int
    total_requests: int
    wall_clock_seconds: float
    successful: int
    failed: int
    status_code_counts: dict[int, int]
    latency_ms_min: float
    latency_ms_p50: float
    latency_ms_p90: float
    latency_ms_p95: float
    latency_ms_p99: float
    latency_ms_max: float
    latency_ms_mean: float
    latency_ms_stdev: float
    throughput_rps: float
    error_rate: float

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "concurrency": self.concurrency,
            "total_requests": self.total_requests,
            "wall_clock_seconds": round(self.wall_clock_seconds, 4),
            "successful": self.successful,
            "failed": self.failed,
            "status_code_counts": dict(self.status_code_counts),
            "latency_ms": {
                "min": round(self.latency_ms_min, 3),
                "p50": round(self.latency_ms_p50, 3),
                "p90": round(self.latency_ms_p90, 3),
                "p95": round(self.latency_ms_p95, 3),
                "p99": round(self.latency_ms_p99, 3),
                "max": round(self.latency_ms_max, 3),
                "mean": round(self.latency_ms_mean, 3),
                "stdev": round(self.latency_ms_stdev, 3),
            },
            "throughput_rps": round(self.throughput_rps, 3),
            "error_rate": round(self.error_rate, 6),
        }


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile over `values` (0 <= pct <= 100).

    Deliberately simple and dependency-free (no numpy) so its behavior is
    easy to hand-verify: sorts, then picks the element at
    `ceil(pct/100 * n) - 1`, clamped into range. This is the same
    "nearest-rank" method most load-testing tools (e.g. wrk, k6) report by
    default, so the numbers this project produces are comparable to what a
    reader would see from those tools.
    """
    if not values:
        raise ValueError("percentile() requires at least one value")
    if not 0 <= pct <= 100:
        raise ValueError(f"pct must be in [0, 100], got {pct}")
    ordered = sorted(values)
    n = len(ordered)
    if pct == 0:
        return ordered[0]
    rank = math.ceil((pct / 100.0) * n)
    rank = min(max(rank, 1), n)
    return ordered[rank - 1]


def aggregate(
    label: str,
    concurrency: int,
    outcomes: list[RequestOutcome],
    wall_clock_seconds: float,
) -> LoadTestResult:
    """Reduces a list of real per-request outcomes (plus the real measured
    wall-clock duration of the whole batch) into one `LoadTestResult`.

    `wall_clock_seconds` is passed in rather than summed from per-request
    latencies on purpose: throughput under concurrency is requests divided
    by *elapsed* time, not by the sum of individual latencies (which would
    double-count overlapping in-flight requests and understate real
    throughput).
    """
    if not outcomes:
        raise ValueError("aggregate() requires at least one outcome")
    if wall_clock_seconds <= 0:
        raise ValueError("wall_clock_seconds must be positive")

    latencies = [o.latency_ms for o in outcomes]
    successful = sum(1 for o in outcomes if o.ok)
    failed = len(outcomes) - successful

    status_counts: dict[int, int] = {}
    for o in outcomes:
        status_counts[o.status_code] = status_counts.get(o.status_code, 0) + 1

    mean = statistics.fmean(latencies)
    stdev = statistics.pstdev(latencies) if len(latencies) > 1 else 0.0

    return LoadTestResult(
        label=label,
        concurrency=concurrency,
        total_requests=len(outcomes),
        wall_clock_seconds=wall_clock_seconds,
        successful=successful,
        failed=failed,
        status_code_counts=status_counts,
        latency_ms_min=min(latencies),
        latency_ms_p50=percentile(latencies, 50),
        latency_ms_p90=percentile(latencies, 90),
        latency_ms_p95=percentile(latencies, 95),
        latency_ms_p99=percentile(latencies, 99),
        latency_ms_max=max(latencies),
        latency_ms_mean=mean,
        latency_ms_stdev=stdev,
        throughput_rps=len(outcomes) / wall_clock_seconds,
        error_rate=failed / len(outcomes),
    )


__all__ = ["RequestOutcome", "LoadTestResult", "percentile", "aggregate"]
