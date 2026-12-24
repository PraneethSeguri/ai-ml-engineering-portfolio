"""Milestone 41: the actual event payload + the Lambda handler that
processes it. This is the "business logic" half of the milestone -- what a
real team would call the thing that justifies having an event-driven
pipeline at all, as opposed to the plumbing (``lambda_emulator.py``,
``event_source_mapping.py``) that merely moves bytes around.

**The real problem this solves.** Milestone 40's agent API answers a
conversation turn synchronously and returns -- the caller gets a reply,
and the trace (Milestone 38) + memory (Milestone 37) data for that turn
live only inside that one session's in-process objects. Nothing durable
ever sees "turn N of session S used tool T and resolved a reference,"
which is exactly the kind of fact a real production team wants aggregated
*asynchronously*, off the request's critical path, into usage/health
dashboards -- without slowing down the reply the user is waiting on. An
SQS-backed, Lambda-triggered pipeline is the standard AWS-native way to do
exactly that: publish a small event the instant the fact is known, return
the reply immediately, and let an independent consumer catch up whenever
it gets scheduled.

**Why JSON-over-SQS, not a direct function call.** Decoupling the
publish from the processing means a slow or temporarily-broken analytics
handler cannot slow down or break a conversation turn, the same
at-least-once-and-isolate-failures argument Milestone 15's own docstring
makes for putting a queue in front of document ingestion.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from typing import Any

from agent_event_access import ConversationTurn, TraceEvent


class AgentTurnEventError(Exception):
    """Raised by ``parse_agent_turn_event`` when an event body is not a
    valid agent-turn-event payload -- the "poison message" case this
    milestone's pipeline must be able to survive (see
    ``agent_event_pipeline.py``'s handler, which lets this propagate so
    the message is retried/dead-lettered rather than silently dropped)."""


def build_agent_turn_event(
    session_id: str, turn: ConversationTurn, trace_events: list[TraceEvent]
) -> str:
    """Builds the JSON string published as one SQS message body, from a
    real ``ConversationTurn`` (Milestone 37) and the real ``TraceEvent``s
    (Milestone 38) recorded during that turn -- exactly what
    ``TracedConversationalAgent.send()`` already hands back as a
    ``TracedTurnResult``, with nothing invented."""
    payload = {
        "session_id": session_id,
        "turn_index": turn.turn_index,
        "tool_name": turn.tool_name,
        "was_reference_resolved": turn.was_reference_resolved,
        "reply_length": len(turn.final_reply),
        "trace_event_count": len(trace_events),
        "trace_step_types": [e.step_type for e in trace_events],
        "trace_had_error": any(not e.ok for e in trace_events if e.ok is not None),
    }
    return json.dumps(payload)


def parse_agent_turn_event(body: str) -> dict[str, Any]:
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise AgentTurnEventError(f"event body is not valid JSON: {exc}") from exc
    required = ("session_id", "turn_index", "tool_name", "was_reference_resolved")
    missing = [key for key in required if key not in payload]
    if missing:
        raise AgentTurnEventError(f"event body is missing required field(s): {missing}")
    return payload


@dataclass
class AnalyticsStore:
    """The durable (for this emulator's lifetime -- in-process, like every
    other store in this repo's agent milestones) side effect the Lambda
    handler produces: aggregated, real counts derived from real processed
    events. Thread-safe because ``event_source_mapping.py``'s HTTP variant
    could in principle be polled from more than one worker, the same
    defensive discipline Milestone 12's ``RateLimiter`` and Milestone 40's
    ``SessionStore`` both apply to their own shared state."""

    total_turns_processed: int = 0
    reference_resolved_count: int = 0
    total_trace_events: int = 0
    turns_with_trace_errors: int = 0
    tool_usage_counts: dict[str, int] = field(default_factory=dict)
    turns_per_session: dict[str, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def record(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self.total_turns_processed += 1
            if payload["was_reference_resolved"]:
                self.reference_resolved_count += 1
            self.total_trace_events += int(payload.get("trace_event_count", 0))
            if payload.get("trace_had_error"):
                self.turns_with_trace_errors += 1
            tool_name = payload.get("tool_name") or "none"
            self.tool_usage_counts[tool_name] = self.tool_usage_counts.get(tool_name, 0) + 1
            session_id = payload["session_id"]
            self.turns_per_session[session_id] = self.turns_per_session.get(session_id, 0) + 1

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "total_turns_processed": self.total_turns_processed,
                "reference_resolved_count": self.reference_resolved_count,
                "total_trace_events": self.total_trace_events,
                "turns_with_trace_errors": self.turns_with_trace_errors,
                "tool_usage_counts": dict(self.tool_usage_counts),
                "turns_per_session": dict(self.turns_per_session),
            }

    def save_json(self, path: str) -> None:
        from pathlib import Path

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n")


def build_agent_turn_analytics_handler(store: AnalyticsStore):
    """Returns a real Lambda handler (``handler(event, context) -> dict``,
    the exact signature ``lambda_emulator.LambdaFunction`` invokes) closed
    over ``store``. A factory (not a bare module-level handler) because
    every test and every pipeline instance needs its *own* independent
    ``AnalyticsStore`` -- the same injected-dependency discipline
    ``agent_turn_events.build_agent_turn_analytics_handler`` shares with
    Milestone 28's ``ModelVersionRegistry`` being constructed fresh per
    test rather than imported as a singleton.

    A malformed event (bad JSON, missing fields) is **not** swallowed here
    -- it propagates as ``AgentTurnEventError``, which
    ``lambda_emulator.LambdaFunction.invoke`` turns into a
    ``LambdaInvocationError`` that ``event_source_mapping.py`` treats as a
    failed invocation (message left un-deleted, eventually dead-lettered).
    A handler that quietly accepted and discarded a bad event would defeat
    the entire point of this milestone's dead-letter-queue path being
    real and testable.
    """

    def handler(event: dict, context) -> dict:  # noqa: ANN001 - LambdaContext at runtime
        payload = parse_agent_turn_event(event["body"])
        store.record(payload)
        return {
            "processed": True,
            "session_id": payload["session_id"],
            "turn_index": payload["turn_index"],
            "function_name": context.function_name,
            "request_id": context.aws_request_id,
        }

    return handler
