"""Pure, deterministic tests for `metrics.py` against hand-computed
expected values -- no HTTP, no threads, no real server. These are the
tests that actually pin down "is the percentile/throughput math correct,"
since a real load-test run is inherently noisy and cannot be used to check
arithmetic.
"""
from __future__ import annotations

import pytest
from metrics import LoadTestResult, RequestOutcome, aggregate, percentile


class TestPercentile:
    def test_p50_of_odd_length_list_is_the_middle_value(self):
        assert percentile([1.0, 2.0, 3.0], 50) == 2.0

    def test_p0_is_the_minimum(self):
        assert percentile([5.0, 1.0, 3.0], 0) == 1.0

    def test_p100_is_the_maximum(self):
        assert percentile([5.0, 1.0, 3.0], 100) == 5.0

    def test_nearest_rank_on_a_known_ten_element_set(self):
        # 1..10: p90 by nearest-rank = ceil(0.90 * 10) = 9th smallest = 9.
        values = [float(v) for v in range(1, 11)]
        assert percentile(values, 90) == 9.0
        assert percentile(values, 95) == 10.0  # ceil(9.5) = 10th smallest = 10
        assert percentile(values, 50) == 5.0  # ceil(5.0) = 5th smallest = 5

    def test_single_value_list_returns_that_value_for_any_percentile(self):
        assert percentile([42.0], 0) == 42.0
        assert percentile([42.0], 50) == 42.0
        assert percentile([42.0], 99) == 42.0

    def test_unsorted_input_is_handled_correctly(self):
        assert percentile([9.0, 1.0, 5.0, 3.0, 7.0], 50) == 5.0

    def test_rejects_empty_list(self):
        with pytest.raises(ValueError, match="at least one value"):
            percentile([], 50)

    @pytest.mark.parametrize("bad_pct", [-1, 100.5, 101, -0.01])
    def test_rejects_out_of_range_percentile(self, bad_pct):
        with pytest.raises(ValueError, match="pct must be in"):
            percentile([1.0, 2.0], bad_pct)


class TestAggregate:
    def _outcome(self, latency_ms: float, status_code: int = 200, ok: bool = True) -> RequestOutcome:
        return RequestOutcome(label="t", latency_ms=latency_ms, status_code=status_code, ok=ok)

    def test_all_successful_known_latencies_produce_exact_expected_stats(self):
        # 10 outcomes, latencies 10..100 in steps of 10ms, over a known
        # 1-second wall clock -> throughput must be exactly 10 req/s.
        outcomes = [self._outcome(float(v)) for v in range(10, 101, 10)]
        result = aggregate("calc", concurrency=4, outcomes=outcomes, wall_clock_seconds=1.0)

        assert isinstance(result, LoadTestResult)
        assert result.total_requests == 10
        assert result.successful == 10
        assert result.failed == 0
        assert result.error_rate == 0.0
        assert result.throughput_rps == 10.0
        assert result.latency_ms_min == 10.0
        assert result.latency_ms_max == 100.0
        assert result.latency_ms_p50 == percentile([float(v) for v in range(10, 101, 10)], 50)
        assert result.latency_ms_mean == pytest.approx(55.0)

    def test_mixed_success_and_failure_counts_and_error_rate(self):
        outcomes = [
            self._outcome(10.0, 200, True),
            self._outcome(12.0, 200, True),
            self._outcome(5.0, 429, False),
            self._outcome(8.0, 500, False),
        ]
        result = aggregate("mixed", concurrency=2, outcomes=outcomes, wall_clock_seconds=2.0)

        assert result.successful == 2
        assert result.failed == 2
        assert result.error_rate == pytest.approx(0.5)
        assert result.status_code_counts == {200: 2, 429: 1, 500: 1}
        assert result.throughput_rps == pytest.approx(2.0)  # 4 requests / 2s

    def test_throughput_uses_wall_clock_not_sum_of_latencies(self):
        # Ten requests each "taking" 100ms, but if they ran concurrently
        # the whole batch only took 150ms wall-clock -- throughput must
        # reflect that overlap (10 / 0.15 =~ 66.7 rps), not naively invert
        # the mean latency (which would wrongly imply ~10 rps).
        outcomes = [self._outcome(100.0) for _ in range(10)]
        result = aggregate("concurrent", concurrency=10, outcomes=outcomes, wall_clock_seconds=0.15)

        assert result.throughput_rps == pytest.approx(10 / 0.15)
        assert result.throughput_rps > 60  # proves it is NOT 1000/100 == 10

    def test_rejects_empty_outcomes(self):
        with pytest.raises(ValueError, match="at least one outcome"):
            aggregate("empty", concurrency=1, outcomes=[], wall_clock_seconds=1.0)

    def test_rejects_non_positive_wall_clock(self):
        with pytest.raises(ValueError, match="wall_clock_seconds must be positive"):
            aggregate("bad", concurrency=1, outcomes=[self._outcome(1.0)], wall_clock_seconds=0.0)

    def test_to_dict_is_json_serializable_and_rounds_consistently(self):
        import json

        outcomes = [self._outcome(1.23456), self._outcome(9.87654)]
        result = aggregate("round", concurrency=1, outcomes=outcomes, wall_clock_seconds=0.5)
        payload = result.to_dict()
        serialized = json.dumps(payload)  # raises if anything isn't JSON-safe
        assert "latency_ms" in json.loads(serialized)
        assert payload["latency_ms"]["mean"] == round(result.latency_ms_mean, 3)
