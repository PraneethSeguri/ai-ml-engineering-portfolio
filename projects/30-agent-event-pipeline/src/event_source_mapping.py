"""Milestone 41: ``EventSourceMapping`` -- the piece that actually makes
this an *event-driven* pipeline rather than two components that merely
coexist. Couples one Milestone 15 ``SqsQueue`` to one ``lambda_emulator.
LambdaFunction``, the same role a real AWS "Lambda event source mapping"
plays for an SQS-triggered function: poll the queue, invoke the function
once per message, delete the message on success, and leave it alone on
failure so the queue's own visibility-timeout/redrive machinery (already
fully built and tested in Milestone 15 -- not reimplemented here) retries
it and, eventually, dead-letters it.

Follows the exact "redrive before receive, not after" ordering Milestone
15's own ``run_consumer_until_drained`` documents and uses, for the same
reason: a message that just hit ``max_receive_count`` is still invisible
(its visibility timeout was just reset by the receive that pushed it over
the limit), so checking for overdrawn messages *before* this pass's
receive is what lets a permanently-failing message actually get diverted
to the DLQ instead of being received indefinitely.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from lambda_emulator import LambdaFunction, LambdaInvocationError


@dataclass
class PollResult:
    """One ``poll_once()`` call's outcome -- real, observable counts, not
    inferred from side effects, the same discipline Milestone 15's
    ``ConsumeResult`` uses."""

    invoked_message_ids: list[str] = field(default_factory=list)
    succeeded_message_ids: list[str] = field(default_factory=list)
    failed_message_ids: list[str] = field(default_factory=list)
    redriven_to_dlq_message_ids: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _event_from_message(message) -> dict:
    """Shapes one received SQS message into the ``event`` dict a Lambda
    handler receives -- mirrors the real AWS SQS-to-Lambda event source
    mapping's ``Records[0].body``/``messageId``/``attributes`` shape
    closely enough to be recognizable, without claiming to be a byte-exact
    reproduction of AWS's actual (much larger) event envelope."""
    return {
        "messageId": message.message_id,
        "receiptHandle": message.receipt_handle,
        "body": message.body,
        "attributes": dict(message.attributes),
        "approximateReceiveCount": message.approximate_receive_count,
    }


class EventSourceMapping:
    """Triggers ``function`` for every message that becomes visible on
    ``queue``. ``now`` is injectable on every method (same pattern
    Milestone 15's ``SqsQueue`` itself uses) so tests can simulate a
    visibility timeout elapsing without a real ``time.sleep``."""

    def __init__(self, queue, function: LambdaFunction, batch_size: int = 10) -> None:
        self.queue = queue
        self.function = function
        self.batch_size = batch_size

    def poll_once(self, now: float | None = None) -> PollResult:
        now = time.time() if now is None else now
        result = PollResult()

        # 1. Redrive first (see module docstring for why this must come
        #    before receiving).
        result.redriven_to_dlq_message_ids.extend(
            self.queue.redrive_expired_overdraws(now=now)
        )

        # 2. Receive whatever is now visible and invoke the function once
        #    per message.
        messages = self.queue.receive_messages(
            max_number_of_messages=self.batch_size, now=now
        )
        for message in messages:
            result.invoked_message_ids.append(message.message_id)
            event = _event_from_message(message)
            try:
                self.function.invoke(event)
            except LambdaInvocationError as exc:
                # Handler failed: leave the message un-deleted so it
                # becomes visible again after the queue's own visibility
                # timeout and gets retried -- exactly the "a message that
                # fails is left alone, not dropped" discipline Milestone
                # 15's ``process_available_messages`` already documents.
                result.failed_message_ids.append(message.message_id)
                result.errors.append(str(exc))
                continue
            self.queue.delete_message(message.receipt_handle)
            result.succeeded_message_ids.append(message.message_id)
        return result

    def drain(self, max_passes: int = 10, now: float | None = None) -> PollResult:
        """Repeatedly ``poll_once`` until a pass finds nothing left to
        invoke or ``max_passes`` is hit -- the same bounded-loop safety
        valve Milestone 15's ``run_consumer_until_drained`` uses, so a
        permanently-poisoned message that keeps failing (and has not yet
        crossed ``max_receive_count``) cannot spin this forever."""
        aggregate = PollResult()
        for _ in range(max_passes):
            pass_result = self.poll_once(now=now)
            aggregate.invoked_message_ids.extend(pass_result.invoked_message_ids)
            aggregate.succeeded_message_ids.extend(pass_result.succeeded_message_ids)
            aggregate.failed_message_ids.extend(pass_result.failed_message_ids)
            aggregate.redriven_to_dlq_message_ids.extend(
                pass_result.redriven_to_dlq_message_ids
            )
            aggregate.errors.extend(pass_result.errors)
            if not pass_result.invoked_message_ids and not pass_result.redriven_to_dlq_message_ids:
                break
        return aggregate
