from __future__ import annotations

from agent_gcp_event_pipeline import (
    DEFAULT_MAX_DELIVERY_ATTEMPTS,
    AgentGcpEventPipeline,
    build_default_agent_gcp_event_pipeline,
)


def test_handle_turn_runs_full_chain_and_updates_both_consumers(shared_tools):
    pipeline = build_default_agent_gcp_event_pipeline(shared_tools)

    result = pipeline.handle_turn("what is 2 + 2", now=0.0)

    assert result.traced_turn.turn.final_reply
    assert result.published_message_id
    assert result.analytics_pull_result.acked_message_ids
    assert result.audit_log_pull_result.acked_message_ids
    assert result.analytics["total_turns_processed"] == 1
    assert result.audit_log["entry_count"] == 1


def test_fan_out_means_one_publish_reaches_both_independent_consumers(shared_tools):
    """The headline claim of this milestone: a single published event
    reaches two independently-progressing consumers without a second
    publish call."""
    pipeline = build_default_agent_gcp_event_pipeline(shared_tools)
    pipeline.handle_turn("what is 10 * 4", now=0.0)
    pipeline.handle_turn("what is 3 + 3", now=0.0)

    analytics = pipeline.analytics_store.to_dict()
    audit = pipeline.audit_log_store.to_dict()
    assert analytics["total_turns_processed"] == 2
    assert audit["entry_count"] == 2
    # Both consumers saw the same two logical turns' tool usage.
    assert analytics["tool_usage_counts"].get("calculate") == 2
    assert {e["tool_name"] for e in audit["entries"]} == {"calculate"}


def test_reference_resolution_is_tracked_across_turns(shared_tools):
    pipeline = build_default_agent_gcp_event_pipeline(shared_tools)
    pipeline.handle_turn("what is 6 * 7", now=0.0)
    pipeline.handle_turn("multiply that by 2", now=0.0)

    analytics = pipeline.analytics_store.to_dict()
    assert analytics["total_turns_processed"] == 2
    assert analytics["reference_resolved_count"] >= 1


def test_poison_event_on_analytics_subscription_eventually_dead_letters(shared_tools, monkeypatch):
    """Forces a real failure path all the way to the DLQ topic -- the same
    "prove the unhappy path, not just the happy path" discipline Milestone
    41's own demo script uses."""
    pipeline = AgentGcpEventPipeline(
        build_default_agent_gcp_event_pipeline(shared_tools).agent,
        max_delivery_attempts=2,
        ack_deadline_seconds=1.0,
    )

    def always_raise(cloud_event):
        raise ValueError("forced analytics failure")

    pipeline.analytics_function.handler = always_raise

    pipeline.handle_turn("what is 1 + 1", now=0.0)
    # Drain further so the forced failure actually walks to the DLQ
    # (handle_turn only does a single pull_once per subscription per
    # turn, matching one real async delivery attempt).
    result = pipeline.analytics_trigger.drain(max_passes=10, now=0.0)
    assert result.dead_lettered_message_ids
    dlq_sub_name = "agent-turn-events-dlq"
    assert pipeline.dlq_topic.name == dlq_sub_name


def test_dead_letter_topic_actually_holds_the_failed_message(shared_tools):
    pipeline = AgentGcpEventPipeline(
        build_default_agent_gcp_event_pipeline(shared_tools).agent,
        max_delivery_attempts=1,
        ack_deadline_seconds=1.0,
    )

    def always_raise(cloud_event):
        raise ValueError("boom")

    pipeline.audit_log_function.handler = always_raise
    pipeline.handle_turn("what is 9 - 3", now=0.0)

    dlq_check_sub = pipeline.dlq_topic.create_subscription("check-sub")
    # max_delivery_attempts=1 means the very first failed delivery is
    # dead-lettered on the next requeue check.
    pipeline.audit_log_trigger.drain(max_passes=5, now=0.0)
    pulled = dlq_check_sub.pull()
    assert len(pulled) == 1


def test_default_max_delivery_attempts_is_reasonable():
    assert DEFAULT_MAX_DELIVERY_ATTEMPTS >= 1
