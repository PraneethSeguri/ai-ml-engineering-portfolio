"""Milestone 41: ``AgentEventPipeline`` -- the end-to-end wiring this
milestone's roadmap line asks for: "AWS project #3: event-driven piece
(e.g. Lambda-style function via LocalStack) triggered by the agent
pipeline, tested against the emulator."

One real `TracedConversationalAgent` (Milestone 40, unchanged) answers a
turn -> the turn + its real trace are published as one SQS message
(Milestone 15's `SqsQueue`, unchanged) -> `EventSourceMapping` polls that
queue and invokes a registered `LambdaFunction` (this milestone's own
`lambda_emulator.py`) running `agent_turn_events.build_agent_turn_analytics_handler`
-> the handler's real side effect (`AnalyticsStore.record`) is what proves
the whole chain actually ran, not just that each piece works in isolation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from agent_event_access import SqsBackend, TracedConversationalAgent, TracedTurnResult
from agent_turn_events import (
    AnalyticsStore,
    build_agent_turn_analytics_handler,
    build_agent_turn_event,
)
from event_source_mapping import EventSourceMapping, PollResult
from lambda_emulator import LambdaRuntime

MAIN_QUEUE_NAME = "agent-turn-events"
DLQ_NAME = "agent-turn-events-dlq"
LAMBDA_FUNCTION_NAME = "agent-turn-analytics"
DEFAULT_MAX_RECEIVE_COUNT = 3
DEFAULT_VISIBILITY_TIMEOUT = 30.0


@dataclass
class HandledTurnResult:
    """One `handle_turn()` call's full, observable outcome -- the real
    conversational reply, the real trace, and the real effect of running
    that turn's event all the way through the queue and the Lambda-style
    function, in one place a caller or a test can assert on directly."""

    traced_turn: TracedTurnResult
    published_message_id: str
    poll_result: PollResult
    analytics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn": self.traced_turn.to_dict(),
            "published_message_id": self.published_message_id,
            "poll_result": {
                "invoked": self.poll_result.invoked_message_ids,
                "succeeded": self.poll_result.succeeded_message_ids,
                "failed": self.poll_result.failed_message_ids,
                "redriven_to_dlq": self.poll_result.redriven_to_dlq_message_ids,
            },
            "analytics": self.analytics,
        }


class AgentEventPipeline:
    """Owns one `TracedConversationalAgent`, one SQS backend (main queue +
    DLQ), one `LambdaRuntime` with the analytics function registered, and
    the `EventSourceMapping` connecting the two. `handle_turn` is the one
    call a caller needs: it drives a full turn through the agent, publishes
    the resulting event, and drains the queue so the Lambda-style handler
    processes it -- matching, in one synchronous call for testability, what
    a real deployment would do asynchronously across a request and a
    separately-scheduled consumer."""

    def __init__(
        self,
        agent: TracedConversationalAgent,
        max_receive_count: int = DEFAULT_MAX_RECEIVE_COUNT,
        visibility_timeout: float = DEFAULT_VISIBILITY_TIMEOUT,
    ) -> None:
        self.agent = agent
        self.analytics_store = AnalyticsStore()

        self.backend = SqsBackend()
        self.dlq = self.backend.create_queue(DLQ_NAME)
        self.queue = self.backend.create_queue(
            MAIN_QUEUE_NAME,
            visibility_timeout=visibility_timeout,
            max_receive_count=max_receive_count,
            dead_letter_queue_name=DLQ_NAME,
        )

        self.runtime = LambdaRuntime()
        self.function = self.runtime.register(
            LAMBDA_FUNCTION_NAME,
            build_agent_turn_analytics_handler(self.analytics_store),
        )
        self.mapping = EventSourceMapping(self.queue, self.function)

    def handle_turn(self, message: str, *, now: float | None = None) -> HandledTurnResult:
        traced_turn = self.agent.send(message)
        body = build_agent_turn_event(
            session_id=id(self.agent).__str__(),
            turn=traced_turn.turn,
            trace_events=traced_turn.trace_events,
        )
        message_id = self.queue.send_message(
            body=body,
            attributes={"tool_name": traced_turn.turn.tool_name or "none"},
        )
        poll_result = self.mapping.poll_once(now=now)
        return HandledTurnResult(
            traced_turn=traced_turn,
            published_message_id=message_id,
            poll_result=poll_result,
            analytics=self.analytics_store.to_dict(),
        )


def build_default_agent_event_pipeline(
    tools: dict[str, Any], max_retries: int = 2
) -> AgentEventPipeline:
    """Mirrors the `build_default_*`/`build_traced_conversational_agent`
    factory-function naming convention every agent milestone in this repo
    already uses. `tools` is the caller-shared, process-wide tool dict
    (e.g. `{MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(), ...}`)
    -- this milestone does not rebuild Milestone 20's real RAG pipeline
    construction cost, same discipline as Milestone 40."""
    from agent_event_access import build_traced_conversational_agent

    agent = build_traced_conversational_agent(tools, max_retries=max_retries)
    return AgentEventPipeline(agent)
