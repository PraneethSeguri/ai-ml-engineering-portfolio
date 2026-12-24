"""Milestone 42: ``PubSubEventTrigger`` -- the piece that actually makes
this event-driven, the GCP counterpart to Milestone 41's
``EventSourceMapping``. Couples one ``Subscription`` (this milestone's
``pubsub_emulator``) to one ``CloudFunction`` (this milestone's
``cloud_function_emulator``): pull messages, build the real CloudEvent
envelope, invoke the function, and **ack on success / nack on failure** --
nack, not "leave it alone," because unlike Milestone 41's SQS-sourced
mapping (which merely omits ``delete_message`` and lets the queue's own
visibility timeout do the rest), real Pub/Sub exposes an explicit,
immediate ``nack`` RPC, and the honest GCP-faithful behavior on a handler
failure is to call it rather than simply doing nothing and waiting for the
ack deadline to pass on its own.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from cloud_function_emulator import (
    CloudFunction,
    CloudFunctionInvocationError,
    build_cloud_event,
)
from pubsub_emulator import Subscription


@dataclass
class PullResult:
    """One ``pull_once()`` call's real, observable outcome -- mirrors
    ``event_source_mapping.PollResult``'s discipline of reporting actual
    IDs rather than only counts."""

    invoked_message_ids: list[str] = field(default_factory=list)
    acked_message_ids: list[str] = field(default_factory=list)
    nacked_message_ids: list[str] = field(default_factory=list)
    dead_lettered_message_ids: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class PubSubEventTrigger:
    """Triggers ``function`` for every message pulled from ``subscription``.
    ``now`` is injectable everywhere (same convention as
    ``event_source_mapping.EventSourceMapping``) so tests can simulate ack
    deadlines elapsing without a real ``time.sleep``."""

    def __init__(
        self, subscription: Subscription, function: CloudFunction, max_messages: int = 10
    ) -> None:
        self.subscription = subscription
        self.function = function
        self.max_messages = max_messages

    def pull_once(self, now: float | None = None) -> PullResult:
        now = time.time() if now is None else now
        result = PullResult()

        # Check for expired (unacked past their ack deadline) deliveries
        # *first*, exactly mirroring Milestone 41's "redrive before
        # receive, not after" ordering and for the identical reason: a
        # delivery that just crossed max_delivery_attempts needs to be
        # dead-lettered before this pass's own pull would otherwise hand it
        # back out again.
        result.dead_lettered_message_ids.extend(self.subscription.requeue_expired(now=now))
        pulled = self.subscription.pull(max_messages=self.max_messages, now=now)
        for ack_id, message in pulled:
            result.invoked_message_ids.append(message.message_id)
            cloud_event = build_cloud_event(
                message_id=message.message_id,
                data=message.data,
                attributes=message.attributes,
                publish_time=message.publish_time,
                subscription=self.subscription.name,
            )
            try:
                self.function.invoke(cloud_event)
            except CloudFunctionInvocationError as exc:
                result.nacked_message_ids.append(message.message_id)
                result.errors.append(str(exc))
                self.subscription.nack(ack_id, now=now)
                continue
            self.subscription.ack(ack_id)
            result.acked_message_ids.append(message.message_id)
        return result

    def drain(self, max_passes: int = 10, now: float | None = None) -> PullResult:
        """Repeatedly ``pull_once`` until a pass pulls nothing and nothing
        is dead-lettered, or ``max_passes`` is hit -- same bounded-loop
        safety valve as ``EventSourceMapping.drain`` (Milestone 41)."""
        aggregate = PullResult()
        for _ in range(max_passes):
            # A nacked message's deadline was set to "already expired," so
            # the *next* pull_once (same simulated `now` or later) will
            # immediately see it as redeliverable -- including dead-letter
            # evaluation performed inside subscription.pull's internal
            # _requeue_expired call.
            before_backlog = self.subscription.backlog_size()
            before_outstanding = self.subscription.outstanding_count()
            pass_result = self.pull_once(now=now)
            aggregate.invoked_message_ids.extend(pass_result.invoked_message_ids)
            aggregate.acked_message_ids.extend(pass_result.acked_message_ids)
            aggregate.nacked_message_ids.extend(pass_result.nacked_message_ids)
            aggregate.dead_lettered_message_ids.extend(pass_result.dead_lettered_message_ids)
            aggregate.errors.extend(pass_result.errors)
            after_backlog = self.subscription.backlog_size()
            after_outstanding = self.subscription.outstanding_count()
            nothing_happened = (
                not pass_result.invoked_message_ids
                and not pass_result.dead_lettered_message_ids
                and before_backlog == after_backlog
                and before_outstanding == after_outstanding
            )
            if nothing_happened:
                break
        return aggregate
