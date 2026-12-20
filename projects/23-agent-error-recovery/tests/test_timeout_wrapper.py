"""Tests for `timeout_wrapper.py` -- real, wall-clock timeout enforcement
around a tool call (Milestone 34's "timeout" failure class).

These tests use real `time.sleep()`-based slow tools and real elapsed-time
measurements (not mocks of `time`), because the thing being proven is that
`call_with_timeout` actually stops waiting at the deadline -- a mocked
clock couldn't demonstrate that. Sleep durations are kept small
(hundredths of a second) so the suite stays fast.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import pytest
from timeout_wrapper import ToolTimeoutError, call_with_timeout


@dataclass
class _SlowTool:
    """A tool whose `call()` sleeps for `delay_seconds` before returning
    `value` (or raising `error` instead, if given)."""

    delay_seconds: float
    value: Any = "done"
    error: Exception | None = None

    def call(self, arguments: dict[str, Any]) -> Any:
        time.sleep(self.delay_seconds)
        if self.error is not None:
            raise self.error
        return self.value


def test_fast_call_within_timeout_returns_normally():
    tool = _SlowTool(delay_seconds=0.01, value={"ok": True})
    result = call_with_timeout(tool, {}, timeout_seconds=0.5)
    assert result == {"ok": True}


def test_slow_call_exceeding_timeout_raises_tool_timeout_error():
    tool = _SlowTool(delay_seconds=0.3)
    with pytest.raises(ToolTimeoutError, match=r"did not complete within 0\.05s"):
        call_with_timeout(tool, {}, timeout_seconds=0.05)


def test_timeout_is_enforced_preemptively_not_after_the_full_delay():
    # Prove `call_with_timeout` doesn't just wait for the slow call to
    # finish and then report a timeout after the fact -- it must return
    # control close to `timeout_seconds`, well before the tool's full
    # (much longer) delay elapses.
    tool = _SlowTool(delay_seconds=2.0)
    start = time.monotonic()
    with pytest.raises(ToolTimeoutError):
        call_with_timeout(tool, {}, timeout_seconds=0.05)
    elapsed = time.monotonic() - start
    assert elapsed < 1.0, f"call_with_timeout waited {elapsed:.3f}s instead of returning near the 0.05s deadline"


def test_exception_raised_within_the_time_budget_propagates_unchanged():
    # A tool that fails *fast* (within budget) should still raise its own
    # exception, not a ToolTimeoutError -- call_with_timeout only
    # intervenes when the deadline is actually missed.
    tool = _SlowTool(delay_seconds=0.01, error=ConnectionError("boom"))
    with pytest.raises(ConnectionError, match="boom"):
        call_with_timeout(tool, {}, timeout_seconds=0.5)


def test_zero_or_negative_timeout_is_rejected():
    tool = _SlowTool(delay_seconds=0.0)
    with pytest.raises(ValueError, match="timeout_seconds must be > 0"):
        call_with_timeout(tool, {}, timeout_seconds=0)
    with pytest.raises(ValueError, match="timeout_seconds must be > 0"):
        call_with_timeout(tool, {}, timeout_seconds=-1)


def test_abandoned_worker_keeps_running_in_background():
    # Documents the real, honest limitation in `timeout_wrapper.py`'s
    # module docstring: Python cannot forcibly kill a running thread, so
    # an abandoned slow call keeps running (its result is just discarded).
    # Proven directly: after the timeout fires, the slow call's side
    # effect (appending to `calls`) still eventually happens.
    calls: list[str] = []

    class _SideEffectTool:
        def call(self, arguments: dict[str, Any]) -> str:
            time.sleep(0.1)
            calls.append("finished")
            return "done"

    with pytest.raises(ToolTimeoutError):
        call_with_timeout(_SideEffectTool(), {}, timeout_seconds=0.02)
    assert calls == [], "the background worker should not have finished yet right after the timeout fires"
    time.sleep(0.2)
    assert calls == ["finished"], "the abandoned worker thread should still complete on its own in the background"
