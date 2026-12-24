"""End-to-end integration tests: a real `TracedConversationalAgent`
(Milestone 40, which itself composes Milestones 31-38 unchanged) wired all
the way through a real SQS-style queue (Milestone 15) to a real
Lambda-style function (this milestone), proving the roadmap's "event-driven
piece... triggered by the agent pipeline" claim with an actual running
pipeline, not a diagram.
"""
from __future__ import annotations

from agent_event_access import build_traced_conversational_agent
from agent_event_pipeline import (
    DLQ_NAME,
    LAMBDA_FUNCTION_NAME,
    MAIN_QUEUE_NAME,
    AgentEventPipeline,
    build_default_agent_event_pipeline,
)


def test_handle_turn_runs_a_real_calculate_turn_end_to_end(shared_tools):
    pipeline = build_default_agent_event_pipeline(shared_tools, max_retries=2)

    result = pipeline.handle_turn("what is 10 * 4?")

    assert result.traced_turn.turn.tool_name == "calculate"
    assert result.traced_turn.turn.numeric_result == 40.0
    assert result.published_message_id in result.poll_result.succeeded_message_ids
    assert result.poll_result.failed_message_ids == []
    assert result.analytics["total_turns_processed"] == 1
    assert result.analytics["tool_usage_counts"]["calculate"] == 1


def test_handle_turn_runs_a_real_rag_query_end_to_end(shared_tools):
    pipeline = build_default_agent_event_pipeline(shared_tools, max_retries=2)

    result = pipeline.handle_turn("search the docs for onboarding steps")

    # Whichever tool the real planner picks, the event must have made it
    # all the way through the queue and the Lambda-style handler.
    assert result.poll_result.failed_message_ids == []
    assert result.analytics["total_turns_processed"] == 1


def test_multiple_turns_accumulate_in_shared_analytics_store(shared_tools):
    pipeline = build_default_agent_event_pipeline(shared_tools, max_retries=2)

    pipeline.handle_turn("what is 2 + 2?")
    pipeline.handle_turn("what is 3 + 3?")
    result = pipeline.handle_turn("what is 4 + 4?")

    assert result.analytics["total_turns_processed"] == 3
    assert result.analytics["tool_usage_counts"]["calculate"] == 3
    # All three turns came from the same TracedConversationalAgent
    # instance, so they're one "session" from the analytics store's point
    # of view.
    assert sum(result.analytics["turns_per_session"].values()) == 3


def test_reference_resolution_is_reflected_in_published_event(shared_tools):
    agent = build_traced_conversational_agent(shared_tools, max_retries=2)
    pipeline = AgentEventPipeline(agent)

    pipeline.handle_turn("what is 5 + 5?")
    follow_up = pipeline.handle_turn("multiply that by 2")

    assert follow_up.traced_turn.turn.was_reference_resolved is True
    assert follow_up.analytics["reference_resolved_count"] == 1


def test_pipeline_wires_the_expected_queue_dlq_and_function_names(shared_tools):
    pipeline = build_default_agent_event_pipeline(shared_tools, max_retries=2)

    assert pipeline.queue.name == MAIN_QUEUE_NAME
    assert pipeline.dlq.name == DLQ_NAME
    assert pipeline.function.name == LAMBDA_FUNCTION_NAME
    assert pipeline.runtime.list_functions() == [LAMBDA_FUNCTION_NAME]
    assert pipeline.queue.dead_letter_queue is pipeline.dlq


def test_handled_turn_result_to_dict_is_json_shaped(shared_tools):
    pipeline = build_default_agent_event_pipeline(shared_tools, max_retries=2)
    result = pipeline.handle_turn("what is 1 + 1?")

    as_dict = result.to_dict()
    assert set(as_dict.keys()) == {"turn", "published_message_id", "poll_result", "analytics"}
    assert as_dict["poll_result"]["succeeded"] == [result.published_message_id]


def test_separate_pipelines_do_not_share_analytics_state(shared_tools):
    pipeline_a = build_default_agent_event_pipeline(shared_tools, max_retries=2)
    pipeline_b = build_default_agent_event_pipeline(shared_tools, max_retries=2)

    pipeline_a.handle_turn("what is 7 + 7?")

    assert pipeline_a.analytics_store.to_dict()["total_turns_processed"] == 1
    assert pipeline_b.analytics_store.to_dict()["total_turns_processed"] == 0
