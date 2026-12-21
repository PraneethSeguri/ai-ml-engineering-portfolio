"""Unit tests for `integration_metrics.py` -- the measurement plumbing used
by the end-to-end agent+RAG tests and the benchmark script. These are pure,
synthetic, fast tests (no real tool/graph calls) so the metrics code itself
is verified in isolation from the real stack it's used to measure.
"""
from __future__ import annotations

import time

import pytest
from integration_metrics import (
    actual_tool_used,
    percentile,
    summarize_latencies,
    timed_call,
)


def test_timed_call_returns_the_function_result():
    timed = timed_call(lambda: 6 * 7)
    assert timed.value == 42


def test_timed_call_measures_real_positive_elapsed_time():
    timed = timed_call(lambda: time.sleep(0.05))
    assert timed.elapsed_seconds >= 0.05
    # Generous upper bound -- this just guards against a unit bug (e.g.
    # measuring from process start), not a tight timing SLA.
    assert timed.elapsed_seconds < 2.0


def test_percentile_matches_hand_computed_values_on_sorted_list():
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert percentile(values, 0) == 10.0
    assert percentile(values, 50) == 30.0
    assert percentile(values, 100) == 50.0


def test_percentile_is_order_independent():
    ordered = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    shuffled = [7.0, 2.0, 9.0, 1.0, 4.0, 10.0, 3.0, 8.0, 5.0, 6.0]
    assert percentile(ordered, 95) == percentile(shuffled, 95)


def test_percentile_rejects_empty_list():
    with pytest.raises(ValueError, match="at least one value"):
        percentile([], 50)


@pytest.mark.parametrize("bad_pct", [-1, 101, 150])
def test_percentile_rejects_out_of_range_pct(bad_pct):
    with pytest.raises(ValueError, match="pct must be"):
        percentile([1.0, 2.0], bad_pct)


def test_summarize_latencies_has_expected_shape_and_values():
    summary = summarize_latencies([0.1, 0.2, 0.3, 0.4, 0.5])
    assert summary["count"] == 5
    assert summary["min_s"] == 0.1
    assert summary["max_s"] == 0.5
    assert summary["mean_s"] == pytest.approx(0.3)
    assert summary["p50_s"] == 0.3


def test_summarize_latencies_rejects_empty_list():
    with pytest.raises(ValueError, match="at least one sample"):
        summarize_latencies([])


class _FakeFunctionCall:
    def __init__(self, name: str):
        self.name = name


class _FakeDirectReply:
    def __init__(self, text: str):
        self.text = text


def test_actual_tool_used_returns_tool_name_when_present():
    state = {"plan": _FakeFunctionCall("query_knowledge_base"), "tool_name": "query_knowledge_base"}
    assert actual_tool_used(state) == "query_knowledge_base"


def test_actual_tool_used_returns_direct_reply_when_no_tool_name():
    state = {"plan": _FakeDirectReply("hi there"), "tool_name": None}
    assert actual_tool_used(state) == "direct_reply"


def test_actual_tool_used_defaults_to_direct_reply_on_missing_fields():
    assert actual_tool_used({}) == "direct_reply"
