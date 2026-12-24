"""Milestone 42: the GCP-specific half of this milestone's business logic
-- decoding a real Pub/Sub-triggered CloudEvent back into the same
cloud-agnostic JSON agent-turn-event payload Milestone 41 already defined
(``agent_gcp_access.parse_agent_turn_event``, reused unchanged), and two
independent Cloud Function handlers that both consume *the same* published
event through Pub/Sub's real fan-out (module docstring point 1 in
``pubsub_emulator.py``) -- something Milestone 41's single-consumer SQS
queue cannot do without a second queue and a second publish call.

**Why two independent consumers is the genuinely new thing this milestone
demonstrates, not busywork.** A real team publishing "agent turn happened"
events plausibly wants *both*: (1) aggregated analytics (Milestone 41
already built this shape) *and* (2) an untouched, append-only audit log of
every raw event for compliance/debugging, which must never be mutated or
summarized away. On AWS/SQS, doing both means either fanning the same
message out via SNS-to-two-SQS-queues first, or publishing twice from the
producer. On GCP, a single topic with two subscriptions does this natively
-- which is precisely the point of this emulator's ``Topic.publish``
fanning out to every attached ``Subscription`` independently. This module
builds both consumers to make that difference concrete and tested, not
just asserted in prose.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_gcp_access import AgentTurnEventError, parse_agent_turn_event
from cloud_function_emulator import decode_pubsub_message_data


def decode_agent_turn_cloud_event(cloud_event: dict) -> dict[str, Any]:
    """Reverses the base64 Pub/Sub-to-Cloud-Functions encoding
    (``cloud_function_emulator.decode_pubsub_message_data``) and parses the
    resulting bytes with Milestone 41's own, unchanged
    ``parse_agent_turn_event`` -- the one place in this milestone where the
    "GCP transport differs, payload shape doesn't" claim in the module
    docstring is actually exercised end-to-end."""
    raw_bytes = decode_pubsub_message_data(cloud_event)
    try:
        body = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AgentTurnEventError(f"event data is not valid UTF-8: {exc}") from exc
    return parse_agent_turn_event(body)


@dataclass
class GcpAnalyticsStore:
    """Deliberately the same aggregation shape as Milestone 41's
    ``AnalyticsStore`` (not imported/subclassed -- Pub/Sub's analytics
    consumer is its own independent Cloud Function in a real deployment,
    so this milestone gives it its own independent class, matching that
    real-world independence) so the two milestones' outputs can be
    compared apples-to-apples in each project's report."""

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
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n")


@dataclass
class AuditLogStore:
    """The second, independent fan-out consumer: an append-only record of
    every raw event this consumer has seen, untouched and unsummarized --
    the thing an analytics aggregator must never be, by design, for a real
    audit trail to be trustworthy."""

    entries: list[dict[str, Any]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def record(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self.entries.append(dict(payload))

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {"entry_count": len(self.entries), "entries": [dict(e) for e in self.entries]}

    def save_json(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n")


def build_gcp_analytics_handler(store: GcpAnalyticsStore):
    """Returns a real 2nd-gen Pub/Sub Cloud Function handler
    (``handler(cloud_event) -> None``, the exact signature
    ``cloud_function_emulator.CloudFunction`` invokes), closed over
    ``store`` -- same injected-per-instance discipline as Milestone 41's
    ``build_agent_turn_analytics_handler``.

    A malformed event is **not** swallowed -- it propagates as
    ``AgentTurnEventError``, which ``CloudFunction.invoke`` wraps as
    ``CloudFunctionInvocationError``, which ``PubSubEventTrigger`` treats as
    a failed invocation (``nack``, eventually dead-lettered) -- the same
    "a handler must not quietly discard a bad event" discipline Milestone
    41 established, now proven against GCP's own real failure semantics
    (explicit ``nack``, not merely "leave it alone").
    """

    def handler(cloud_event: dict) -> None:
        payload = decode_agent_turn_cloud_event(cloud_event)
        store.record(payload)

    return handler


def build_gcp_audit_log_handler(store: AuditLogStore):
    """The second Cloud Function consuming the *same* published events via
    a second, independent subscription -- see module docstring for why
    this is the genuinely new thing this milestone demonstrates over
    Milestone 41's single-consumer AWS pipeline."""

    def handler(cloud_event: dict) -> None:
        payload = decode_agent_turn_cloud_event(cloud_event)
        store.record(payload)

    return handler
