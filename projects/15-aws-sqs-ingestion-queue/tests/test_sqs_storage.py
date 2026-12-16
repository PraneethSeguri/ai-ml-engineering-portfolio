import time

import pytest
from src.sqs_storage import (
    QueueAlreadyExistsError,
    QueueNotFoundError,
    ReceiptHandleInvalidError,
    SqsBackend,
)


@pytest.fixture
def backend():
    return SqsBackend()


def test_create_queue_then_duplicate_raises(backend):
    backend.create_queue("q1")
    with pytest.raises(QueueAlreadyExistsError):
        backend.create_queue("q1")


def test_get_missing_queue_raises(backend):
    with pytest.raises(QueueNotFoundError):
        backend.get_queue("nope")


def test_list_queues_sorted(backend):
    backend.create_queue("b")
    backend.create_queue("a")
    assert backend.list_queues() == ["a", "b"]


def test_delete_queue_removes_it(backend):
    backend.create_queue("q1")
    backend.delete_queue("q1")
    with pytest.raises(QueueNotFoundError):
        backend.get_queue("q1")


def test_send_and_receive_roundtrip(backend):
    queue = backend.create_queue("q1")
    queue.send_message("hello")
    received = queue.receive_messages(max_number_of_messages=1)
    assert len(received) == 1
    assert received[0].body == "hello"
    assert received[0].approximate_receive_count == 1


def test_send_empty_body_rejected(backend):
    queue = backend.create_queue("q1")
    with pytest.raises(Exception):
        queue.send_message("")


def test_received_message_is_invisible_until_timeout_expires(backend):
    queue = backend.create_queue("q1", visibility_timeout=10.0)
    queue.send_message("hello")
    now = 1000.0
    queue.receive_messages(max_number_of_messages=1, now=now)
    # Immediately after receiving, a second receive sees nothing -- the
    # message is in flight, not deleted and not re-offered.
    assert queue.receive_messages(max_number_of_messages=1, now=now + 1) == []
    # After the visibility timeout elapses, it's offered again (at-least-
    # once delivery: nobody deleted it, so it comes back).
    redelivered = queue.receive_messages(max_number_of_messages=1, now=now + 11)
    assert len(redelivered) == 1
    assert redelivered[0].approximate_receive_count == 2


def test_receipt_handle_changes_on_each_receive(backend):
    queue = backend.create_queue("q1", visibility_timeout=0.0)
    queue.send_message("hello")
    first = queue.receive_messages(max_number_of_messages=1, now=0)[0]
    second = queue.receive_messages(max_number_of_messages=1, now=1)[0]
    assert first.receipt_handle != second.receipt_handle
    # Deleting with the now-stale first receipt handle must fail -- it no
    # longer matches the message's current (second) receipt handle.
    with pytest.raises(ReceiptHandleInvalidError):
        queue.delete_message(first.receipt_handle)
    # The current (second) handle does work.
    queue.delete_message(second.receipt_handle)


def test_delete_with_unknown_receipt_handle_raises(backend):
    queue = backend.create_queue("q1")
    with pytest.raises(ReceiptHandleInvalidError):
        queue.delete_message("not-a-real-handle")


def test_delete_removes_message_permanently(backend):
    queue = backend.create_queue("q1", visibility_timeout=0.0)
    queue.send_message("hello")
    received = queue.receive_messages(max_number_of_messages=1, now=0)[0]
    queue.delete_message(received.receipt_handle)
    assert queue.receive_messages(max_number_of_messages=1, now=100) == []
    assert queue.approximate_number_of_messages(now=100) == 0


def test_change_message_visibility_extends_invisibility(backend):
    queue = backend.create_queue("q1", visibility_timeout=5.0)
    queue.send_message("hello")
    received = queue.receive_messages(max_number_of_messages=1, now=0)[0]
    # Without intervention it would become visible again at t=5.
    queue.change_message_visibility(received.receipt_handle, 100.0, now=0)
    assert queue.receive_messages(max_number_of_messages=1, now=5) == []
    assert len(queue.receive_messages(max_number_of_messages=1, now=101)) == 1


def test_approximate_counts_track_visible_vs_in_flight(backend):
    queue = backend.create_queue("q1", visibility_timeout=10.0)
    queue.send_message("a")
    queue.send_message("b")
    assert queue.approximate_number_of_messages(now=0) == 2
    assert queue.approximate_number_of_messages_not_visible(now=0) == 0
    queue.receive_messages(max_number_of_messages=1, now=0)
    assert queue.approximate_number_of_messages(now=0) == 1
    assert queue.approximate_number_of_messages_not_visible(now=0) == 1


def test_max_number_of_messages_caps_batch_size(backend):
    queue = backend.create_queue("q1")
    for i in range(5):
        queue.send_message(f"msg-{i}")
    received = queue.receive_messages(max_number_of_messages=3, now=0)
    assert len(received) == 3


def test_redrive_requires_dlq_configuration(backend):
    backend.create_queue("dlq")
    queue = backend.create_queue(
        "main", visibility_timeout=0.0, max_receive_count=2, dead_letter_queue_name="dlq"
    )
    queue.send_message("poison")
    # Receive it twice (reaching max_receive_count) without deleting.
    queue.receive_messages(max_number_of_messages=1, now=0)
    queue.receive_messages(max_number_of_messages=1, now=1)
    moved = queue.redrive_expired_overdraws(now=2)
    assert len(moved) == 1
    dlq = backend.get_queue("dlq")
    assert dlq.approximate_number_of_messages(now=2) == 1
    dlq_message = dlq.receive_messages(max_number_of_messages=1, now=2)[0]
    assert dlq_message.body == "poison"
    assert dlq_message.attributes["OriginalQueue"] == "main"
    assert dlq_message.attributes["MovedToDlqReason"] == "MaxReceiveCountExceeded"


def test_message_below_max_receive_count_is_not_redriven(backend):
    backend.create_queue("dlq")
    queue = backend.create_queue(
        "main", visibility_timeout=0.0, max_receive_count=5, dead_letter_queue_name="dlq"
    )
    queue.send_message("ok-eventually")
    queue.receive_messages(max_number_of_messages=1, now=0)
    moved = queue.redrive_expired_overdraws(now=1)
    assert moved == []
    assert queue.approximate_number_of_messages(now=1) == 1


def test_queue_without_dlq_never_redrives(backend):
    queue = backend.create_queue("main", visibility_timeout=0.0, max_receive_count=1)
    queue.send_message("stuck")
    queue.receive_messages(max_number_of_messages=1, now=0)
    assert queue.redrive_expired_overdraws(now=1) == []
    # Still in the main queue, not lost.
    assert queue.approximate_number_of_messages(now=1) == 1


def test_create_queue_with_missing_dlq_name_raises(backend):
    with pytest.raises(QueueNotFoundError):
        backend.create_queue("main", dead_letter_queue_name="does-not-exist-yet")


def test_in_flight_message_still_invisible_message_is_not_overdrawn_before_due(backend):
    """A message with receive_count >= max_receive_count that is still
    within its current visibility window must NOT be redriven yet -- real
    SQS only redrives at the moment the message would next become due for
    redelivery, not the instant the count threshold is crossed."""
    backend.create_queue("dlq")
    queue = backend.create_queue(
        "main", visibility_timeout=100.0, max_receive_count=1, dead_letter_queue_name="dlq"
    )
    queue.send_message("poison")
    queue.receive_messages(max_number_of_messages=1, now=0)
    # Still well within the 100s visibility window.
    assert queue.redrive_expired_overdraws(now=1) == []
    assert queue.approximate_number_of_messages_not_visible(now=1) == 1


def test_real_time_default_does_not_require_explicit_now(backend):
    queue = backend.create_queue("q1")
    queue.send_message("hello")
    received = queue.receive_messages(max_number_of_messages=1)
    assert len(received) == 1
    before = time.time()
    queue.delete_message(received[0].receipt_handle)
    assert time.time() >= before
