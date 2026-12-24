from __future__ import annotations

import json

import pytest
from agent_turn_events import (
    AgentTurnEventError,
    AnalyticsStore,
    build_agent_turn_analytics_handler,
    build_agent_turn_event,
    parse_agent_turn_event,
)
from lambda_emulator import LambdaInvocationError, LambdaRuntime


class _FakeTurn:
    def __init__(self, turn_index, tool_name, was_reference_resolved, final_reply):
        self.turn_index = turn_index
        self.tool_name = tool_name
        self.was_reference_resolved = was_reference_resolved
        self.final_reply = final_reply


class _FakeTraceEvent:
    def __init__(self, step_type, ok):
        self.step_type = step_type
        self.ok = ok


def test_build_agent_turn_event_shape():
    turn = _FakeTurn(0, "calculate", False, "2 + 2 = 4")
    events = [_FakeTraceEvent("tool_call", True)]
    body = build_agent_turn_event("session-1", turn, events)
    payload = json.loads(body)
    assert payload["session_id"] == "session-1"
    assert payload["turn_index"] == 0
    assert payload["tool_name"] == "calculate"
    assert payload["was_reference_resolved"] is False
    assert payload["reply_length"] == len("2 + 2 = 4")
    assert payload["trace_event_count"] == 1
    assert payload["trace_step_types"] == ["tool_call"]
    assert payload["trace_had_error"] is False


def test_build_agent_turn_event_flags_trace_error():
    turn = _FakeTurn(1, None, True, "ok")
    events = [_FakeTraceEvent("tool_call", False)]
    body = build_agent_turn_event("session-2", turn, events)
    payload = json.loads(body)
    assert payload["trace_had_error"] is True
    assert payload["tool_name"] is None


def test_parse_agent_turn_event_round_trips():
    turn = _FakeTurn(2, "rag_query", True, "answer")
    body = build_agent_turn_event("s", turn, [])
    payload = parse_agent_turn_event(body)
    assert payload["session_id"] == "s"
    assert payload["tool_name"] == "rag_query"


def test_parse_agent_turn_event_rejects_invalid_json():
    with pytest.raises(AgentTurnEventError):
        parse_agent_turn_event("{not json")


def test_parse_agent_turn_event_rejects_missing_fields():
    with pytest.raises(AgentTurnEventError):
        parse_agent_turn_event(json.dumps({"session_id": "s"}))


def test_analytics_store_records_one_event():
    store = AnalyticsStore()
    store.record(
        {
            "session_id": "s1",
            "turn_index": 0,
            "tool_name": "calculate",
            "was_reference_resolved": False,
            "trace_event_count": 2,
            "trace_had_error": False,
        }
    )
    snapshot = store.to_dict()
    assert snapshot["total_turns_processed"] == 1
    assert snapshot["reference_resolved_count"] == 0
    assert snapshot["total_trace_events"] == 2
    assert snapshot["tool_usage_counts"] == {"calculate": 1}
    assert snapshot["turns_per_session"] == {"s1": 1}


def test_analytics_store_aggregates_across_sessions_and_tools():
    store = AnalyticsStore()
    events = [
        {"session_id": "s1", "turn_index": 0, "tool_name": "calculate",
         "was_reference_resolved": False, "trace_event_count": 1, "trace_had_error": False},
        {"session_id": "s1", "turn_index": 1, "tool_name": "rag_query",
         "was_reference_resolved": True, "trace_event_count": 2, "trace_had_error": False},
        {"session_id": "s2", "turn_index": 0, "tool_name": None,
         "was_reference_resolved": False, "trace_event_count": 0, "trace_had_error": True},
    ]
    for e in events:
        store.record(e)
    snapshot = store.to_dict()
    assert snapshot["total_turns_processed"] == 3
    assert snapshot["reference_resolved_count"] == 1
    assert snapshot["total_trace_events"] == 3
    assert snapshot["turns_with_trace_errors"] == 1
    assert snapshot["tool_usage_counts"] == {"calculate": 1, "rag_query": 1, "none": 1}
    assert snapshot["turns_per_session"] == {"s1": 2, "s2": 1}


def test_analytics_store_save_json_writes_real_file(tmp_path):
    store = AnalyticsStore()
    store.record(
        {
            "session_id": "s1",
            "turn_index": 0,
            "tool_name": "calculate",
            "was_reference_resolved": False,
            "trace_event_count": 1,
            "trace_had_error": False,
        }
    )
    out_path = tmp_path / "reports" / "analytics.json"
    store.save_json(str(out_path))
    assert out_path.exists()
    loaded = json.loads(out_path.read_text())
    assert loaded["total_turns_processed"] == 1


def test_handler_processes_valid_event_through_lambda_runtime():
    store = AnalyticsStore()
    runtime = LambdaRuntime()
    runtime.register("analytics", build_agent_turn_analytics_handler(store))

    turn = _FakeTurn(0, "calculate", False, "4")
    body = build_agent_turn_event("s1", turn, [])
    response = runtime.invoke("analytics", {"body": body})

    assert response["processed"] is True
    assert response["session_id"] == "s1"
    assert response["function_name"] == "analytics"
    assert store.to_dict()["total_turns_processed"] == 1


def test_handler_raises_on_malformed_event_so_it_is_retried_not_dropped():
    store = AnalyticsStore()
    runtime = LambdaRuntime()
    fn = runtime.register("analytics", build_agent_turn_analytics_handler(store))

    with pytest.raises(LambdaInvocationError) as excinfo:
        runtime.invoke("analytics", {"body": "not valid json"})

    assert isinstance(excinfo.value.original, AgentTurnEventError)
    # The bad event must NOT have been silently recorded.
    assert store.to_dict()["total_turns_processed"] == 0
    assert fn.error_count == 1
