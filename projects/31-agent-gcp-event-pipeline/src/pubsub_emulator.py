"""Milestone 42: a from-scratch emulator of the specific parts of
**Google Cloud Pub/Sub** that matter for building a real event-driven
pipeline -- the GCP counterpart to Milestone 26/41's AWS SQS emulator
(``projects/15-aws-sqs-ingestion-queue/src/sqs_storage.py``).

Toolchain check performed before writing a single line here (same
discipline as every prior AWS/GCP substitution in this repo -- Milestones
10, 11, 26, 27, 41)::

    python3 -c "import google.cloud.pubsub_v1"   -> ModuleNotFoundError
    python3 -c "import google.cloud"              -> ModuleNotFoundError

No PyPI network access in this environment (confirmed again this session,
same offline constraint every prior cloud milestone hit), so a real
``google-cloud-pubsub`` client cannot even be installed to point at a real
GCP project -- and GCP Pub/Sub, unlike AWS's LocalStack, has no official
local-emulator *Python package*; the real local emulator ships as a Java
jar inside the ``gcloud`` CLI (``gcloud beta emulators pubsub start``),
which also is not available offline here. Built a real, tested, from
scratch emulator instead, exactly the substitution this repo has made for
every cloud milestone so far.

Deliberately **not** a copy-paste of ``sqs_storage.py`` with renamed
classes -- Pub/Sub's actual delivery model is genuinely different from
SQS's, and this emulator models the real differences that matter for an
interview-credible understanding of the two:

1. **Fan-out, not point-to-point.** An SQS queue has exactly one logical
   set of consumers competing for each message. A Pub/Sub **topic** can
   have *many* independent **subscriptions**, and a published message is
   delivered to *every* subscription's own, independent queue -- one
   publish, N independent deliveries. This emulator's ``Topic.publish``
   fans out to every attached ``Subscription`` by giving each one its own
   copy of the message with its own independent ack state, so one
   subscription acking or failing a message never affects another
   subscription's copy of the same message.
2. **Ack deadline, not visibility timeout -- same idea, GCP's own name and
   default (10s in real GCP; configurable here).** A pulled-but-unacked
   message becomes redeliverable again once its ack deadline elapses,
   mirroring SQS's visibility timeout mechanically, but modeled
   independently per subscription (see point 1) rather than shared.
3. **``nack()`` is a first-class, immediate operation in real Pub/Sub** --
   a subscriber can explicitly say "redeliver this now" rather than only
   relying on a deadline timing out. SQS has no equivalent single-call
   operation (you'd have to call ``ChangeMessageVisibility`` with a
   timeout of 0). This emulator implements ``nack()`` as an immediate
   deadline expiry, exactly matching real Pub/Sub's documented behavior.
4. **Dead-lettering is keyed on ``delivery_attempt`` per subscription**,
   using a real GCP concept (``deadLetterPolicy.maxDeliveryAttempts``,
   GCP's valid range is 5-100; this emulator does not enforce that GCP-side
   minimum since it is a quota/validation detail, not a mechanical one)
   and forwards the *original* message to a configured dead-letter topic,
   from which it can be re-pulled by yet another subscription -- dead
   letters are themselves just a regular topic in real Pub/Sub, which this
   emulator also reflects (the DLQ is a ``Topic``, not a special type).
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field


class PubSubError(Exception):
    """Base class for every error this emulator raises."""


class TopicNotFoundError(PubSubError):
    pass


class TopicAlreadyExistsError(PubSubError):
    pass


class SubscriptionNotFoundError(PubSubError):
    pass


class SubscriptionAlreadyExistsError(PubSubError):
    pass


class AckIdInvalidError(PubSubError):
    """Raised when ``ack``/``nack`` is given an ack ID that does not exist
    or no longer refers to an outstanding (pulled, unacked) message --
    mirrors real Pub/Sub's behavior of silently-but-safely ignoring stale
    ack IDs server-side, except here it is surfaced to callers so tests can
    assert on it rather than papering over the bug class."""


@dataclass
class PubSubMessage:
    """One message as a subscriber sees it: real Pub/Sub wraps the
    publisher's raw bytes in ``message.data`` plus free-form
    ``attributes``, and stamps a server-assigned ``message_id`` and
    ``publish_time`` -- modeled faithfully here because Milestone 44 (if
    reached) and this milestone's own Cloud Function emulator decode
    exactly this envelope shape."""

    message_id: str
    data: bytes
    attributes: dict = field(default_factory=dict)
    publish_time: float = field(default_factory=time.time)
    ordering_key: str = ""


@dataclass
class _OutstandingDelivery:
    """One subscription's private, independent delivery record for one
    message -- this is what makes fan-out (point 1 in the module
    docstring) actually independent per-subscription rather than shared
    mutable state."""

    message: PubSubMessage
    ack_id: str
    delivery_attempt: int
    ack_deadline_at: float


class DeadLetterPolicy:
    """Mirrors real Pub/Sub's ``deadLetterPolicy``: a subscription can name
    another topic to receive a message's original body once
    ``max_delivery_attempts`` pulls have all gone unacked."""

    def __init__(self, dead_letter_topic: Topic, max_delivery_attempts: int = 5) -> None:
        if max_delivery_attempts < 1:
            raise PubSubError("max_delivery_attempts must be >= 1")
        self.dead_letter_topic = dead_letter_topic
        self.max_delivery_attempts = max_delivery_attempts


class Subscription:
    """A Pub/Sub pull subscription attached to exactly one topic. Holds its
    own independent, ordered backlog and its own map of currently
    outstanding (pulled-but-unacked) deliveries -- entirely separate from
    any other subscription on the same topic."""

    def __init__(
        self,
        name: str,
        topic: Topic,
        ack_deadline_seconds: float = 10.0,
        dead_letter_policy: DeadLetterPolicy | None = None,
    ) -> None:
        if ack_deadline_seconds <= 0:
            raise PubSubError("ack_deadline_seconds must be > 0")
        self.name = name
        self.topic = topic
        self.ack_deadline_seconds = ack_deadline_seconds
        self.dead_letter_policy = dead_letter_policy
        self._backlog: list[PubSubMessage] = []
        self._outstanding: dict[str, _OutstandingDelivery] = {}
        # delivery_attempt is tracked per message_id so a message that is
        # nacked/expired and re-pulled keeps counting toward the dead
        # letter policy, the same way real Pub/Sub's per-message
        # ``deliveryAttempt`` counter does.
        self._delivery_attempts: dict[str, int] = {}

    # -- internal: called only by Topic.publish ---------------------------
    def _deliver(self, message: PubSubMessage) -> None:
        self._backlog.append(message)

    def _requeue_expired(self, now: float) -> list[str]:
        """Moves any outstanding delivery whose ack deadline has passed
        back onto the backlog (or, if it has now exhausted its dead letter
        policy's ``max_delivery_attempts``, forwards it to the dead letter
        topic instead). Returns the message IDs that were dead-lettered
        this call, mirroring ``SqsQueue.redrive_expired_overdraws``'s
        return-the-real-ids discipline (Milestone 15/41)."""
        dead_lettered: list[str] = []
        expired_ack_ids = [
            ack_id
            for ack_id, delivery in self._outstanding.items()
            if delivery.ack_deadline_at <= now
        ]
        for ack_id in expired_ack_ids:
            delivery = self._outstanding.pop(ack_id)
            if (
                self.dead_letter_policy is not None
                and delivery.delivery_attempt >= self.dead_letter_policy.max_delivery_attempts
            ):
                self.dead_letter_policy.dead_letter_topic.publish(
                    data=delivery.message.data,
                    attributes=dict(delivery.message.attributes),
                )
                dead_lettered.append(delivery.message.message_id)
            else:
                self._backlog.append(delivery.message)
        return dead_lettered

    def requeue_expired(self, now: float | None = None) -> list[str]:
        """Public wrapper around ``_requeue_expired`` so a caller (e.g.
        ``PubSubEventTrigger``) can observe which message IDs were just
        dead-lettered as a direct, attributable result of this check,
        rather than only as an invisible side effect of ``pull``."""
        return self._requeue_expired(time.time() if now is None else now)

    def pull(self, max_messages: int = 10, now: float | None = None) -> list[tuple[str, PubSubMessage]]:
        """Pulls up to ``max_messages`` from the backlog, returning
        ``(ack_id, message)`` pairs -- real Pub/Sub's pull response shape
        (``ReceivedMessage.ack_id``/``.message``). Each returned message
        becomes outstanding until ``ack``/``nack`` or its ack deadline
        elapses."""
        now = time.time() if now is None else now
        self._requeue_expired(now)
        taken: list[tuple[str, PubSubMessage]] = []
        while self._backlog and len(taken) < max_messages:
            message = self._backlog.pop(0)
            ack_id = str(uuid.uuid4())
            attempt = self._delivery_attempts.get(message.message_id, 0) + 1
            self._delivery_attempts[message.message_id] = attempt
            self._outstanding[ack_id] = _OutstandingDelivery(
                message=message,
                ack_id=ack_id,
                delivery_attempt=attempt,
                ack_deadline_at=now + self.ack_deadline_seconds,
            )
            taken.append((ack_id, message))
        return taken

    def ack(self, ack_id: str) -> None:
        """Permanently removes a delivery -- real Pub/Sub guarantees
        at-least-once delivery, so acking is the subscriber's only way to
        tell the service "done, never redeliver this.\""""
        if ack_id not in self._outstanding:
            raise AckIdInvalidError(f"ack_id {ack_id!r} is not outstanding")
        del self._outstanding[ack_id]

    def nack(self, ack_id: str, now: float | None = None) -> None:
        """Immediately expires this delivery's ack deadline so the next
        ``pull``/``_requeue_expired`` call redelivers (or dead-letters) it
        right away -- see module docstring point 3 for why this differs
        from SQS, which has no equivalent single-call "redeliver now.\""""
        if ack_id not in self._outstanding:
            raise AckIdInvalidError(f"ack_id {ack_id!r} is not outstanding")
        self._outstanding[ack_id].ack_deadline_at = (time.time() if now is None else now) - 1

    def backlog_size(self) -> int:
        return len(self._backlog)

    def outstanding_count(self) -> int:
        return len(self._outstanding)


class Topic:
    """A Pub/Sub topic: owns zero or more ``Subscription``s and fans every
    published message out to all of them independently (module docstring
    point 1)."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.subscriptions: dict[str, Subscription] = {}

    def create_subscription(
        self,
        name: str,
        ack_deadline_seconds: float = 10.0,
        dead_letter_policy: DeadLetterPolicy | None = None,
    ) -> Subscription:
        if name in self.subscriptions:
            raise SubscriptionAlreadyExistsError(f"subscription {name!r} already exists")
        sub = Subscription(
            name=name,
            topic=self,
            ack_deadline_seconds=ack_deadline_seconds,
            dead_letter_policy=dead_letter_policy,
        )
        self.subscriptions[name] = sub
        return sub

    def publish(self, data: bytes, attributes: dict | None = None, ordering_key: str = "") -> str:
        """Publishes one message, fanning it out as an independent copy to
        every current subscription. Returns the server-assigned
        ``message_id`` (real Pub/Sub's ``publish`` call returns exactly
        this)."""
        if not isinstance(data, (bytes, bytearray)):
            raise PubSubError("Pub/Sub message data must be bytes (encode it first)")
        message_id = str(uuid.uuid4())
        publish_time = time.time()
        for sub in self.subscriptions.values():
            # Each subscription gets its own PubSubMessage instance (same
            # message_id/data/attributes, independent object) so mutating
            # one subscription's delivery bookkeeping can never leak into
            # another's.
            sub._deliver(
                PubSubMessage(
                    message_id=message_id,
                    data=bytes(data),
                    attributes=dict(attributes or {}),
                    publish_time=publish_time,
                    ordering_key=ordering_key,
                )
            )
        return message_id


class PubSubBackend:
    """The top-level emulator entry point -- mirrors
    ``sqs_storage.SqsBackend``'s role of owning every named resource (here:
    topics) so a test or a pipeline can be handed one backend instance
    instead of wiring up globals."""

    def __init__(self) -> None:
        self._topics: dict[str, Topic] = {}

    def create_topic(self, name: str) -> Topic:
        if name in self._topics:
            raise TopicAlreadyExistsError(f"topic {name!r} already exists")
        topic = Topic(name)
        self._topics[name] = topic
        return topic

    def get_topic(self, name: str) -> Topic:
        try:
            return self._topics[name]
        except KeyError as exc:
            raise TopicNotFoundError(f"topic {name!r} does not exist") from exc

    def topic_names(self) -> list[str]:
        return sorted(self._topics)
