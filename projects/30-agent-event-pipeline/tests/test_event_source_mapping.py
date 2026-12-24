"""Tests for `EventSourceMapping` -- the SQS-to-Lambda trigger. Uses a real
`SqsBackend`/`SqsQueue` from Milestone 15 (unchanged) and a real
`LambdaRuntime`/`LambdaFunction` from this milestone, exactly the two
"real, not mocked" components this milestone's roadmap line asks to be
"tested against the emulator."
"""
from __future__ import annotations

from agent_event_access import SqsBackend
from event_source_mapping import EventSourceMapping
from lambda_emulator import LambdaRuntime

MAIN_QUEUE = "test-queue"
DLQ = "test-queue-dlq"


def _backend_with_queue(max_receive_count=3, visibility_timeout=10.0):
    backend = SqsBackend()
    dlq = backend.create_queue(DLQ)
    queue = backend.create_queue(
        MAIN_QUEUE,
        visibility_timeout=visibility_timeout,
        max_receive_count=max_receive_count,
        dead_letter_queue_name=DLQ,
    )
    return backend, queue, dlq


class _CountingHandler:
    """A real, ground-truth call counter -- the same "count real
    invocations independently of the thing being tested" discipline
    Milestone 27's `FlakyTool` test double uses, applied here to prove the
    event source mapping invoked the function exactly as many times as it
    claims to have."""

    def __init__(self):
        self.calls = []

    def __call__(self, event, context):
        self.calls.append(event)
        return {"ok": True}


class _AlwaysFailsHandler:
    def __init__(self):
        self.calls = 0

    def __call__(self, event, context):
        self.calls += 1
        raise ValueError(f"always fails (call {self.calls})")


def test_poll_once_with_no_messages_invokes_nothing():
    _, queue, _ = _backend_with_queue()
    runtime = LambdaRuntime()
    fn = runtime.register("fn", _CountingHandler())
    mapping = EventSourceMapping(queue, fn)

    result = mapping.poll_once(now=0)

    assert result.invoked_message_ids == []
    assert result.succeeded_message_ids == []
    assert result.failed_message_ids == []
    assert result.redriven_to_dlq_message_ids == []


def test_poll_once_success_path_invokes_and_deletes_message():
    _, queue, _ = _backend_with_queue()
    handler = _CountingHandler()
    runtime = LambdaRuntime()
    fn = runtime.register("fn", handler)
    mapping = EventSourceMapping(queue, fn)

    message_id = queue.send_message(body="hello world", attributes={"k": "v"})
    result = mapping.poll_once(now=0)

    assert result.invoked_message_ids == [message_id]
    assert result.succeeded_message_ids == [message_id]
    assert result.failed_message_ids == []
    assert len(handler.calls) == 1
    assert handler.calls[0]["body"] == "hello world"
    assert handler.calls[0]["attributes"] == {"k": "v"}
    # The message was really deleted -- not left in the queue.
    assert queue.approximate_number_of_messages(now=0) == 0
    assert fn.success_count == 1


def test_poll_once_event_shape_carries_receive_count():
    _, queue, _ = _backend_with_queue()
    handler = _CountingHandler()
    runtime = LambdaRuntime()
    fn = runtime.register("fn", handler)
    mapping = EventSourceMapping(queue, fn)

    queue.send_message(body="x")
    mapping.poll_once(now=0)

    assert handler.calls[0]["approximateReceiveCount"] == 1
    assert "messageId" in handler.calls[0]
    assert "receiptHandle" in handler.calls[0]


def test_failed_invocation_leaves_message_undeleted_for_retry():
    _, queue, _ = _backend_with_queue(max_receive_count=5, visibility_timeout=10.0)
    handler = _AlwaysFailsHandler()
    runtime = LambdaRuntime()
    fn = runtime.register("flaky", handler)
    mapping = EventSourceMapping(queue, fn)

    queue.send_message(body="poison")
    result = mapping.poll_once(now=0)

    assert result.failed_message_ids != []
    assert result.succeeded_message_ids == []
    assert handler.calls == 1
    # Message still exists (not visible yet -- visibility timeout holds it).
    assert queue.approximate_number_of_messages(now=5) == 0
    assert queue.approximate_number_of_messages_not_visible(now=5) == 1
    # Once the visibility timeout elapses, it comes back for retry.
    assert queue.approximate_number_of_messages(now=11) == 1


def test_repeated_failures_eventually_dead_letter_the_message():
    _, queue, dlq = _backend_with_queue(max_receive_count=2, visibility_timeout=10.0)
    handler = _AlwaysFailsHandler()
    runtime = LambdaRuntime()
    fn = runtime.register("flaky", handler)
    mapping = EventSourceMapping(queue, fn)

    queue.send_message(body="poison")

    # Pass 1: receive_count becomes 1, invocation fails, left in queue.
    result_1 = mapping.poll_once(now=0)
    assert result_1.failed_message_ids != []
    assert result_1.redriven_to_dlq_message_ids == []

    # Pass 2: after visibility timeout elapses, receive_count becomes 2
    # (== max_receive_count), invocation fails again.
    result_2 = mapping.poll_once(now=11)
    assert result_2.failed_message_ids != []
    assert result_2.redriven_to_dlq_message_ids == []

    # Pass 3: the message is now overdrawn (receive_count >= max) and due
    # again -- the redrive-before-receive step moves it to the DLQ before
    # it would be received/invoked a third time.
    result_3 = mapping.poll_once(now=22)
    assert result_3.redriven_to_dlq_message_ids != []
    assert result_3.invoked_message_ids == []  # moved before it could be received again

    # The handler was invoked exactly twice -- not a third time -- and the
    # DLQ really holds the poison message's original body.
    assert handler.calls == 2
    dlq_messages = dlq.receive_messages(max_number_of_messages=1, now=22)
    assert len(dlq_messages) == 1
    assert dlq_messages[0].body == "poison"
    assert dlq_messages[0].attributes["MovedToDlqReason"] == "MaxReceiveCountExceeded"


def test_drain_processes_multiple_messages_in_one_call():
    _, queue, _ = _backend_with_queue()
    handler = _CountingHandler()
    runtime = LambdaRuntime()
    fn = runtime.register("fn", handler)
    mapping = EventSourceMapping(queue, fn, batch_size=10)

    for i in range(5):
        queue.send_message(body=f"msg-{i}")

    result = mapping.drain(now=0)

    assert len(result.succeeded_message_ids) == 5
    assert len(handler.calls) == 5
    assert queue.approximate_number_of_messages(now=0) == 0


def test_drain_stops_when_max_passes_hit_on_permanently_failing_queue():
    _, queue, _ = _backend_with_queue(max_receive_count=100, visibility_timeout=0.0)
    handler = _AlwaysFailsHandler()
    runtime = LambdaRuntime()
    fn = runtime.register("flaky", handler)
    mapping = EventSourceMapping(queue, fn)

    queue.send_message(body="never succeeds")
    # visibility_timeout=0.0 means the message becomes visible again
    # immediately, so without max_passes this would loop forever.
    result = mapping.drain(max_passes=4, now=0)

    assert handler.calls == 4
    assert len(result.failed_message_ids) == 4
    assert result.redriven_to_dlq_message_ids == []
