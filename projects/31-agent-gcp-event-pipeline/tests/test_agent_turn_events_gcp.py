from __future__ import annotations

import pytest
from agent_gcp_access import AgentTurnEventError
from agent_turn_events_gcp import (
    AuditLogStore,
    GcpAnalyticsStore,
    build_gcp_analytics_handler,
    build_gcp_audit_log_handler,
    decode_agent_turn_cloud_event,
)
from cloud_function_emulator import build_cloud_event


def _cloud_event_for(payload_json: str):
    return build_cloud_event(
        message_id="m1",
        data=payload_json.encode("utf-8"),
        attributes={},
        publish_time=1.0,
        subscription="sub",
    )


def test_decode_agent_turn_cloud_event_roundtrips_real_payload():
    body = (
        '{"session_id": "s1", "turn_index": 0, "tool_name": "calculator", '
        '"was_reference_resolved": false, "reply_length": 10, '
        '"trace_event_count": 2, "trace_step_types": ["plan", "act"], '
        '"trace_had_error": false}'
    )
    cloud_event = _cloud_event_for(body)
    payload = decode_agent_turn_cloud_event(cloud_event)
    assert payload["session_id"] == "s1"
    assert payload["tool_name"] == "calculator"


def test_decode_agent_turn_cloud_event_rejects_malformed_json():
    cloud_event = _cloud_event_for("not json at all")
    with pytest.raises(AgentTurnEventError):
        decode_agent_turn_cloud_event(cloud_event)


def test_decode_agent_turn_cloud_event_rejects_missing_required_fields():
    cloud_event = _cloud_event_for('{"session_id": "s1"}')
    with pytest.raises(AgentTurnEventError):
        decode_agent_turn_cloud_event(cloud_event)


def _valid_payload_json(session_id="s1", tool_name="calculator", resolved=False, trace_error=False):
    import json

    return json.dumps(
        {
            "session_id": session_id,
            "turn_index": 0,
            "tool_name": tool_name,
            "was_reference_resolved": resolved,
            "reply_length": 5,
            "trace_event_count": 3,
            "trace_step_types": ["plan"],
            "trace_had_error": trace_error,
        }
    )


def test_gcp_analytics_store_records_real_counts():
    store = GcpAnalyticsStore()
    handler = build_gcp_analytics_handler(store)
    handler(_cloud_event_for(_valid_payload_json(tool_name="calculator", resolved=True)))
    handler(_cloud_event_for(_valid_payload_json(tool_name="rag_query", resolved=False)))

    snapshot = store.to_dict()
    assert snapshot["total_turns_processed"] == 2
    assert snapshot["reference_resolved_count"] == 1
    assert snapshot["tool_usage_counts"] == {"calculator": 1, "rag_query": 1}
    assert snapshot["total_trace_events"] == 6


def test_gcp_analytics_handler_propagates_malformed_event():
    store = GcpAnalyticsStore()
    handler = build_gcp_analytics_handler(store)
    with pytest.raises(AgentTurnEventError):
        handler(_cloud_event_for("garbage"))
    # A rejected event must not have been recorded.
    assert store.to_dict()["total_turns_processed"] == 0


def test_audit_log_store_records_raw_untouched_entries():
    store = AuditLogStore()
    handler = build_gcp_audit_log_handler(store)
    payload_json = _valid_payload_json(session_id="s42")
    handler(_cloud_event_for(payload_json))

    snapshot = store.to_dict()
    assert snapshot["entry_count"] == 1
    assert snapshot["entries"][0]["session_id"] == "s42"


def test_audit_log_handler_propagates_malformed_event():
    store = AuditLogStore()
    handler = build_gcp_audit_log_handler(store)
    with pytest.raises(AgentTurnEventError):
        handler(_cloud_event_for("{}"))
    assert store.to_dict()["entry_count"] == 0


def test_analytics_and_audit_log_are_independent_stores():
    """Fan-out means both consumers process the same logical event without
    sharing state -- recording into one must never affect the other."""
    analytics = GcpAnalyticsStore()
    audit = AuditLogStore()
    analytics_handler = build_gcp_analytics_handler(analytics)
    audit_handler = build_gcp_audit_log_handler(audit)

    event = _cloud_event_for(_valid_payload_json())
    analytics_handler(event)
    assert analytics.to_dict()["total_turns_processed"] == 1
    assert audit.to_dict()["entry_count"] == 0

    audit_handler(event)
    assert audit.to_dict()["entry_count"] == 1
    assert analytics.to_dict()["total_turns_processed"] == 1


def test_store_save_json_writes_real_file(tmp_path):
    store = GcpAnalyticsStore()
    build_gcp_analytics_handler(store)(_cloud_event_for(_valid_payload_json()))
    out_path = tmp_path / "nested" / "analytics.json"
    store.save_json(str(out_path))
    assert out_path.exists()

    audit = AuditLogStore()
    build_gcp_audit_log_handler(audit)(_cloud_event_for(_valid_payload_json()))
    audit_path = tmp_path / "audit.json"
    audit.save_json(str(audit_path))
    assert audit_path.exists()
