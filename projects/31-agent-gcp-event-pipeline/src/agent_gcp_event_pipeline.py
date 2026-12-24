"""Milestone 42: ``AgentGcpEventPipeline`` -- the end-to-end wiring this
milestone's roadmap line asks for: "GCP project #3: equivalent
event-driven/serverless piece on GCP free tier or emulator for the agent
pipeline."

One real ``TracedConversationalAgent`` (Milestone 40, unchanged) answers a
turn -> the turn + its real trace are published **once** to a Pub/Sub
topic (this milestone's ``pubsub_emulator.Topic``) -> that one publish
fans out independently to **two** subscriptions -> two independent
``PubSubEventTrigger``\\ s each invoke their own ``CloudFunction``:

- ``agent-turn-analytics`` -- aggregates the same kind of counts
  Milestone 41's AWS pipeline aggregates (tool usage, reference
  resolution, trace error rate), proving the *payload* contract is
  cloud-agnostic.
- ``agent-turn-audit-log`` -- independently records every raw event
  untouched, proving GCP's native multi-subscription fan-out actually
  works: one publish, two independently-progressing, independently
  failable consumers, with no code duplication of the publish step.

This is the one genuinely new, GCP-specific behavior Milestone 41's
single-queue AWS pipeline has no equivalent for without publishing twice
or layering SNS in front of two SQS queues -- see
``agent_turn_events_gcp.py``'s module docstring for the full comparison.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_gcp_access import (
    TracedConversationalAgent,
    TracedTurnResult,
    build_agent_turn_event,
    build_traced_conversational_agent,
)
from agent_turn_events_gcp import (
    AuditLogStore,
    GcpAnalyticsStore,
    build_gcp_analytics_handler,
    build_gcp_audit_log_handler,
)
from cloud_function_emulator import CloudFunctionRuntime
from pubsub_emulator import (  # noqa: F401 (PubSubMessage re-exported for callers/tests)
    DeadLetterPolicy,
    PubSubBackend,
    PubSubMessage,
)
from pubsub_event_trigger import PubSubEventTrigger, PullResult

TOPIC_NAME = "agent-turn-events"
DLQ_TOPIC_NAME = "agent-turn-events-dlq"
ANALYTICS_SUBSCRIPTION_NAME = "agent-turn-analytics-sub"
AUDIT_LOG_SUBSCRIPTION_NAME = "agent-turn-audit-log-sub"
ANALYTICS_FUNCTION_NAME = "agent-turn-analytics"
AUDIT_LOG_FUNCTION_NAME = "agent-turn-audit-log"
DEFAULT_MAX_DELIVERY_ATTEMPTS = 3
DEFAULT_ACK_DEADLINE_SECONDS = 30.0


@dataclass
class HandledTurnResult:
    """One ``handle_turn()`` call's full, observable outcome across both
    fan-out consumers -- mirrors ``agent_event_pipeline.HandledTurnResult``
    (Milestone 41)'s discipline of surfacing the real reply, the real
    trace, and the real effect on *every* downstream consumer in one
    place."""

    traced_turn: TracedTurnResult
    published_message_id: str
    analytics_pull_result: PullResult
    audit_log_pull_result: PullResult
    analytics: dict[str, Any]
    audit_log: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        def _pull_dict(pr: PullResult) -> dict[str, Any]:
            return {
                "invoked": pr.invoked_message_ids,
                "acked": pr.acked_message_ids,
                "nacked": pr.nacked_message_ids,
                "dead_lettered": pr.dead_lettered_message_ids,
            }

        return {
            "turn": self.traced_turn.to_dict(),
            "published_message_id": self.published_message_id,
            "analytics_pull_result": _pull_dict(self.analytics_pull_result),
            "audit_log_pull_result": _pull_dict(self.audit_log_pull_result),
            "analytics": self.analytics,
            "audit_log": self.audit_log,
        }


class AgentGcpEventPipeline:
    """Owns one ``TracedConversationalAgent``, one Pub/Sub backend (one
    topic + a shared DLQ topic + two independent subscriptions), one
    ``CloudFunctionRuntime`` with both consumer functions deployed, and the
    two ``PubSubEventTrigger``\\ s connecting each subscription to its
    function. ``handle_turn`` drives a full turn through the agent,
    publishes the resulting event once, and drains both subscriptions so
    both Cloud-Function-style handlers process it -- matching, in one
    synchronous call for testability, what a real deployment would do
    asynchronously (each subscription scheduled/scaled independently by
    Cloud Functions' own infrastructure)."""

    def __init__(
        self,
        agent: TracedConversationalAgent,
        max_delivery_attempts: int = DEFAULT_MAX_DELIVERY_ATTEMPTS,
        ack_deadline_seconds: float = DEFAULT_ACK_DEADLINE_SECONDS,
    ) -> None:
        self.agent = agent
        self.analytics_store = GcpAnalyticsStore()
        self.audit_log_store = AuditLogStore()

        self.backend = PubSubBackend()
        self.dlq_topic = self.backend.create_topic(DLQ_TOPIC_NAME)
        self.topic = self.backend.create_topic(TOPIC_NAME)

        dead_letter_policy = DeadLetterPolicy(
            dead_letter_topic=self.dlq_topic, max_delivery_attempts=max_delivery_attempts
        )
        self.analytics_subscription = self.topic.create_subscription(
            ANALYTICS_SUBSCRIPTION_NAME,
            ack_deadline_seconds=ack_deadline_seconds,
            dead_letter_policy=dead_letter_policy,
        )
        self.audit_log_subscription = self.topic.create_subscription(
            AUDIT_LOG_SUBSCRIPTION_NAME,
            ack_deadline_seconds=ack_deadline_seconds,
            dead_letter_policy=dead_letter_policy,
        )

        self.runtime = CloudFunctionRuntime()
        self.analytics_function = self.runtime.deploy(
            ANALYTICS_FUNCTION_NAME, build_gcp_analytics_handler(self.analytics_store)
        )
        self.audit_log_function = self.runtime.deploy(
            AUDIT_LOG_FUNCTION_NAME, build_gcp_audit_log_handler(self.audit_log_store)
        )

        self.analytics_trigger = PubSubEventTrigger(
            self.analytics_subscription, self.analytics_function
        )
        self.audit_log_trigger = PubSubEventTrigger(
            self.audit_log_subscription, self.audit_log_function
        )

    def handle_turn(self, message: str, *, now: float | None = None) -> HandledTurnResult:
        traced_turn = self.agent.send(message)
        body = build_agent_turn_event(
            session_id=id(self.agent).__str__(),
            turn=traced_turn.turn,
            trace_events=traced_turn.trace_events,
        )
        message_id = self.topic.publish(
            data=body.encode("utf-8"),
            attributes={"tool_name": traced_turn.turn.tool_name or "none"},
        )
        analytics_pull_result = self.analytics_trigger.pull_once(now=now)
        audit_log_pull_result = self.audit_log_trigger.pull_once(now=now)
        return HandledTurnResult(
            traced_turn=traced_turn,
            published_message_id=message_id,
            analytics_pull_result=analytics_pull_result,
            audit_log_pull_result=audit_log_pull_result,
            analytics=self.analytics_store.to_dict(),
            audit_log=self.audit_log_store.to_dict(),
        )


def build_default_agent_gcp_event_pipeline(
    tools: dict[str, Any], max_retries: int = 2
) -> AgentGcpEventPipeline:
    """Mirrors ``agent_event_pipeline.build_default_agent_event_pipeline``
    (Milestone 41)'s factory-function naming convention. ``tools`` is the
    caller-shared, process-wide tool dict -- this milestone does not
    rebuild Milestone 20's real RAG pipeline construction cost, same
    discipline as Milestones 40/41."""
    agent = build_traced_conversational_agent(tools, max_retries=max_retries)
    return AgentGcpEventPipeline(agent)
