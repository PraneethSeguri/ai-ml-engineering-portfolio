"""Tests for `tracer.py` -- the core `Tracer`/`TraceEvent` primitives,
independent of any agent. These tests check the recorder itself is
correct before anything built on top of it is trusted."""
from __future__ import annotations

import json

import pytest
from tracer import Tracer


def test_step_records_one_event_with_real_timing_and_sequence():
    tracer = Tracer()
    with tracer.step("widget", label="do_thing", inputs={"x": 1}) as rec:
        rec.outputs = {"y": 2}
        rec.ok = True

    assert len(tracer.events) == 1
    event = tracer.events[0]
    assert event.step_type == "widget"
    assert event.label == "do_thing"
    assert event.inputs == {"x": 1}
    assert event.outputs == {"y": 2}
    assert event.ok is True
    assert event.error is None
    assert event.seq == 1
    assert event.duration_ms >= 0.0
    assert event.start_ts > 0.0


def test_sequence_numbers_increase_monotonically_and_survive_reset():
    tracer = Tracer()
    with tracer.step("a", label="a", inputs={}):
        pass
    with tracer.step("b", label="b", inputs={}):
        pass
    assert [e.seq for e in tracer.events] == [1, 2]

    tracer.reset()
    assert tracer.events == []
    with tracer.step("c", label="c", inputs={}):
        pass
    # Sequence keeps counting up across a reset -- a seq is unique for the
    # whole Tracer's lifetime, not just "since the last reset".
    assert tracer.events[0].seq == 3


def test_an_exception_inside_a_step_is_recorded_as_failed_and_reraised():
    tracer = Tracer()
    with pytest.raises(ValueError, match="boom"):
        with tracer.step("widget", label="do_thing", inputs={"x": 1}):
            raise ValueError("boom")

    assert len(tracer.events) == 1
    event = tracer.events[0]
    assert event.ok is False
    assert "boom" in event.error
    assert "ValueError" in event.error


def test_events_of_filters_by_step_type_preserving_order():
    tracer = Tracer()
    with tracer.step("tool_call", label="t1", inputs={}):
        pass
    with tracer.step("plan", label="p1", inputs={}):
        pass
    with tracer.step("tool_call", label="t2", inputs={}):
        pass

    tool_events = tracer.events_of("tool_call")
    assert [e.label for e in tool_events] == ["t1", "t2"]


def test_to_dict_and_write_json_round_trip(tmp_path):
    tracer = Tracer()
    with tracer.step("tool_call", label="calculate", inputs={"arguments": {"expression": "1+1"}}) as rec:
        rec.outputs = {"ok": True, "output": {"result": 2}}
        rec.ok = True

    as_dict = tracer.to_dict()
    assert as_dict["event_count"] == 1
    # Must actually be JSON-serializable, not just "looks like a dict" --
    # a structured trace that can't be written to a log file isn't useful
    # for the debuggability this milestone asks for.
    serialized = json.dumps(as_dict)
    assert "calculate" in serialized

    out_path = tmp_path / "trace.json"
    tracer.write_json(str(out_path))
    loaded = json.loads(out_path.read_text())
    assert loaded["event_count"] == 1
    assert loaded["events"][0]["label"] == "calculate"
    assert loaded["events"][0]["outputs"]["output"]["result"] == 2


class _ObjWithToDict:
    def to_dict(self):
        return {"nested": [1, 2, {"a": "b"}]}


def test_json_safe_handles_to_dict_objects_and_non_jsonable_fallback():
    tracer = Tracer()
    with tracer.step("widget", label="w", inputs={"obj": _ObjWithToDict()}) as rec:
        rec.outputs = {"weird": object()}
        rec.ok = True
    serialized = tracer.to_dict()
    # The to_dict()-bearing input is rendered via its own to_dict(), not repr().
    assert serialized["events"][0]["inputs"]["obj"]["nested"][2]["a"] == "b"
    # A genuinely non-JSON-safe value still serializes (as its repr), rather
    # than crashing the whole trace dump.
    assert isinstance(serialized["events"][0]["outputs"]["weird"], str)
    json.dumps(serialized)  # must not raise
