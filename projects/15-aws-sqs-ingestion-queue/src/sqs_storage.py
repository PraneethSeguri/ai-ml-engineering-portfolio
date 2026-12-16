"""Core SQS-shaped queueing logic, independent of any HTTP transport.

This is the "storage" layer for the SQS emulator, mirroring the
``projects/04-aws-s3-storage-workflow/src/storage.py`` split between
storage logic and the Flask transport wrapping it (``sqs_emulator.py``
plays the same role here as ``s3_emulator.py`` does there).

Real SQS semantics this deliberately reproduces, because a document-
ingestion pipeline's correctness depends on all of them, not just
"a message gets from A to B":

- **At-least-once delivery.** A message is never deleted on receive. It
  becomes temporarily *invisible* for a visibility timeout, and is
  delivered again if nobody deletes it in time (e.g. the consumer
  crashed mid-processing). Consumers downstream MUST be idempotent.
- **Receipt handles change on every receive.** Deleting a message
  requires the *most recent* receipt handle; an older handle (a strong
  hint whoever's using it is dangerously stale -- e.g. a consumer that
  is about to delete a message whose visibility timeout already expired
  and was redelivered to someone else) is rejected rather than silently
  accepted.
- **approximate** receive/visible counts. SQS itself documents these
  as *approximate*, not exact, because it's a distributed system; this
  emulator is a single process so they're actually exact here, but the
  field names and the "approximate" framing are kept to match the real
  API shape a caller would code against.
- **Dead-letter redrive.** A queue can declare a ``max_receive_count``
  and a dead-letter queue name. A message that is received more than
  that many times without being deleted is moved to the DLQ instead of
  being redelivered forever -- the real mechanism that keeps one
  permanently-broken "poison" message from blocking a whole pipeline.

Not modeled (documented, not silently implied): FIFO queues/dedup,
batch operations beyond simple loops, long-polling wait (receive is
synchronous and returns immediately with whatever's available), and
server-side encryption.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field


class QueueError(Exception):
    """Base class for all SQS-storage errors, carrying a real-SQS-shaped error code."""

    error_code = "UnknownError"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class QueueAlreadyExistsError(QueueError):
    error_code = "QueueAlreadyExists"


class QueueNotFoundError(QueueError):
    error_code = "AWS.SimpleQueueService.NonExistentQueue"


class ReceiptHandleInvalidError(QueueError):
    error_code = "ReceiptHandleIsInvalid"


class InvalidMessageError(QueueError):
    error_code = "InvalidMessageContents"


@dataclass
class _StoredMessage:
    message_id: str
    body: str
    attributes: dict = field(default_factory=dict)
    enqueued_at: float = field(default_factory=time.time)
    receive_count: int = 0
    visible_at: float = 0.0  # <=now means visible/available to receive
    current_receipt_handle: str | None = None


@dataclass
class ReceivedMessage:
    message_id: str
    receipt_handle: str
    body: str
    attributes: dict
    approximate_receive_count: int


class SqsQueue:
    """One queue's state: pending/in-flight messages plus its own redrive policy."""

    def __init__(
        self,
        name: str,
        visibility_timeout: float = 30.0,
        max_receive_count: int | None = None,
        dead_letter_queue: SqsQueue | None = None,
    ):
        self.name = name
        self.visibility_timeout = visibility_timeout
        self.max_receive_count = max_receive_count
        self.dead_letter_queue = dead_letter_queue
        self._messages: dict[str, _StoredMessage] = {}
        self._lock = threading.Lock()

    # ---- producer side --------------------------------------------------

    def send_message(self, body: str, attributes: dict | None = None) -> str:
        if not isinstance(body, str) or body == "":
            raise InvalidMessageError("MessageBody must be a non-empty string")
        message_id = str(uuid.uuid4())
        with self._lock:
            self._messages[message_id] = _StoredMessage(
                message_id=message_id,
                body=body,
                attributes=dict(attributes or {}),
                visible_at=0.0,  # immediately visible
            )
        return message_id

    # ---- consumer side ----------------------------------------------------

    def receive_messages(
        self, max_number_of_messages: int = 1, now: float | None = None
    ) -> list[ReceivedMessage]:
        now = time.time() if now is None else now
        received: list[ReceivedMessage] = []
        with self._lock:
            candidates = [
                m
                for m in self._messages.values()
                if m.visible_at <= now
            ]
            # Oldest-enqueued-first is not an SQS *guarantee* (standard
            # queues are explicitly best-effort/unordered), but it keeps
            # this emulator's demo output deterministic and readable.
            candidates.sort(key=lambda m: m.enqueued_at)
            for msg in candidates[: max(0, max_number_of_messages)]:
                msg.receive_count += 1
                msg.visible_at = now + self.visibility_timeout
                msg.current_receipt_handle = str(uuid.uuid4())
                received.append(
                    ReceivedMessage(
                        message_id=msg.message_id,
                        receipt_handle=msg.current_receipt_handle,
                        body=msg.body,
                        attributes=dict(msg.attributes),
                        approximate_receive_count=msg.receive_count,
                    )
                )
        return received

    def delete_message(self, receipt_handle: str) -> None:
        with self._lock:
            target = None
            for msg in self._messages.values():
                if msg.current_receipt_handle == receipt_handle:
                    target = msg
                    break
            if target is None:
                raise ReceiptHandleInvalidError(
                    "The receipt handle does not match the latest one for this "
                    "message, or the message no longer exists (already deleted, "
                    "or already moved to a dead-letter queue)."
                )
            del self._messages[target.message_id]

    def change_message_visibility(
        self, receipt_handle: str, visibility_timeout: float, now: float | None = None
    ) -> None:
        now = time.time() if now is None else now
        with self._lock:
            for msg in self._messages.values():
                if msg.current_receipt_handle == receipt_handle:
                    msg.visible_at = now + visibility_timeout
                    return
            raise ReceiptHandleInvalidError(
                "The receipt handle does not match the latest one for this message."
            )

    def redrive_expired_overdraws(self, now: float | None = None) -> list[str]:
        """Move any message that has exceeded ``max_receive_count`` to the DLQ.

        Real SQS performs this check lazily, at the moment a message would
        next become visible again after exceeding the redrive policy's
        ``maxReceiveCount``. Modeling it as an explicit, separately-called
        step (rather than hiding it inside ``receive_messages``) keeps the
        "a message got redriven" event something a caller/test can observe
        and assert on directly, instead of inferring it from a missing
        message.
        """
        if self.max_receive_count is None or self.dead_letter_queue is None:
            return []
        now = time.time() if now is None else now
        moved: list[_StoredMessage] = []
        with self._lock:
            overdrawn = [
                m
                for m in self._messages.values()
                if m.visible_at <= now and m.receive_count >= self.max_receive_count
            ]
            for msg in overdrawn:
                del self._messages[msg.message_id]
                moved.append(msg)
        for msg in moved:
            # The DLQ message carries the *real, original* body (not a
            # placeholder) -- preserving the poison message's actual
            # content is the whole point of a dead-letter queue: an
            # operator needs to inspect what actually broke, and this
            # project's own consumer (`ingestion_queue_workflow.py`)
            # reports on real DLQ contents, not a stand-in.
            attrs = dict(msg.attributes)
            attrs["OriginalQueue"] = self.name
            attrs["OriginalMessageId"] = msg.message_id
            attrs["MovedToDlqReason"] = "MaxReceiveCountExceeded"
            attrs["ApproximateReceiveCountAtRedrive"] = str(msg.receive_count)
            self.dead_letter_queue.send_message(body=msg.body, attributes=attrs)
        return [m.message_id for m in moved]

    def approximate_number_of_messages(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        with self._lock:
            return sum(1 for m in self._messages.values() if m.visible_at <= now)

    def approximate_number_of_messages_not_visible(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        with self._lock:
            return sum(1 for m in self._messages.values() if m.visible_at > now)


class SqsBackend:
    """All queues in one emulated "account" -- what ``sqs_emulator.py`` wraps in HTTP."""

    def __init__(self):
        self._queues: dict[str, SqsQueue] = {}
        self._lock = threading.Lock()

    def create_queue(
        self,
        name: str,
        visibility_timeout: float = 30.0,
        max_receive_count: int | None = None,
        dead_letter_queue_name: str | None = None,
    ) -> SqsQueue:
        with self._lock:
            if name in self._queues:
                raise QueueAlreadyExistsError(f"queue {name!r} already exists")
            dlq = None
            if dead_letter_queue_name is not None:
                dlq = self._queues.get(dead_letter_queue_name)
                if dlq is None:
                    raise QueueNotFoundError(
                        f"dead-letter queue {dead_letter_queue_name!r} must be "
                        "created before the queue that redrives into it"
                    )
            queue = SqsQueue(
                name=name,
                visibility_timeout=visibility_timeout,
                max_receive_count=max_receive_count,
                dead_letter_queue=dlq,
            )
            self._queues[name] = queue
            return queue

    def get_queue(self, name: str) -> SqsQueue:
        with self._lock:
            queue = self._queues.get(name)
        if queue is None:
            raise QueueNotFoundError(f"queue {name!r} does not exist")
        return queue

    def list_queues(self) -> list[str]:
        with self._lock:
            return sorted(self._queues.keys())

    def delete_queue(self, name: str) -> None:
        with self._lock:
            if name not in self._queues:
                raise QueueNotFoundError(f"queue {name!r} does not exist")
            del self._queues[name]
