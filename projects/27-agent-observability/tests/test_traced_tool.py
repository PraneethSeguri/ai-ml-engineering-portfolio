"""Tests for `traced_tool.py` -- `TracedTool` in isolation, against
Milestone 21's real `CalculatorTool`, before trusting it wired into a
whole agent."""
from __future__ import annotations

from calculator_tool import CalculatorTool
from traced_tool import TracedTool
from tracer import Tracer


def test_traced_tool_spec_passes_through_unchanged():
    tracer = Tracer()
    real = CalculatorTool()
    traced = TracedTool(real, tracer)
    assert traced.spec is real.spec
    assert traced.wrapped is real


def test_successful_call_is_traced_with_real_inputs_and_outputs():
    tracer = Tracer()
    traced = TracedTool(CalculatorTool(), tracer)

    result = traced.call({"expression": "(3 + 4) * 2"})

    assert result.ok is True
    assert result.output["result"] == 14
    assert len(tracer.events) == 1
    event = tracer.events[0]
    assert event.step_type == "tool_call"
    assert event.label == "calculate"
    assert event.inputs["tool_name"] == "calculate"
    assert event.inputs["arguments"] == {"expression": "(3 + 4) * 2"}
    assert event.outputs["output"]["result"] == 14
    assert event.ok is True
    assert event.error is None


def test_failed_call_is_traced_with_the_real_error_and_the_real_result_still_returned():
    tracer = Tracer()
    traced = TracedTool(CalculatorTool(), tracer)

    result = traced.call({"expression": "1 / 0"})

    assert result.ok is False
    assert "division by zero" in result.error
    event = tracer.events[0]
    assert event.ok is False
    assert "division by zero" in event.error
    # TracedTool must never swallow or alter the real tool's own result --
    # it only observes it.
    assert event.outputs["error"] == result.error


def test_multiple_calls_on_the_same_traced_tool_each_get_their_own_event_in_order():
    tracer = Tracer()
    traced = TracedTool(CalculatorTool(), tracer)

    traced.call({"expression": "1 + 1"})
    traced.call({"expression": "2 + 2"})
    traced.call({"expression": "3 + 3"})

    assert [e.outputs["output"]["result"] for e in tracer.events] == [2, 4, 6]
    assert [e.seq for e in tracer.events] == [1, 2, 3]
