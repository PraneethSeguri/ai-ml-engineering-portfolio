from __future__ import annotations

import pytest
from pubsub_emulator import (
    AckIdInvalidError,
    DeadLetterPolicy,
    PubSubBackend,
    PubSubError,
    SubscriptionAlreadyExistsError,
    TopicAlreadyExistsError,
    TopicNotFoundError,
)


def test_create_and_get_topic_roundtrips():
    backend = PubSubBackend()
    created = backend.create_topic("t1")
    fetched = backend.get_topic("t1")
    assert created is fetched
    assert backend.topic_names() == ["t1"]


def test_create_duplicate_topic_raises():
    backend = PubSubBackend()
    backend.create_topic("t1")
    with pytest.raises(TopicAlreadyExistsError):
        backend.create_topic("t1")


def test_get_missing_topic_raises():
    backend = PubSubBackend()
    with pytest.raises(TopicNotFoundError):
        backend.get_topic("nope")


def test_create_duplicate_subscription_raises():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    topic.create_subscription("s1")
    with pytest.raises(SubscriptionAlreadyExistsError):
        topic.create_subscription("s1")


def test_subscription_rejects_non_positive_ack_deadline():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    with pytest.raises(PubSubError):
        topic.create_subscription("s1", ack_deadline_seconds=0)


def test_publish_rejects_non_bytes_data():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    with pytest.raises(PubSubError):
        topic.publish(data="not bytes")  # type: ignore[arg-type]


def test_publish_with_no_subscriptions_does_not_error():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    message_id = topic.publish(data=b"hello")
    assert isinstance(message_id, str) and message_id


def test_single_subscription_pull_then_ack_empties_backlog():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1")
    topic.publish(data=b"hello", attributes={"k": "v"})

    assert sub.backlog_size() == 1
    pulled = sub.pull()
    assert len(pulled) == 1
    ack_id, message = pulled[0]
    assert message.data == b"hello"
    assert message.attributes == {"k": "v"}
    assert sub.backlog_size() == 0
    assert sub.outstanding_count() == 1

    sub.ack(ack_id)
    assert sub.outstanding_count() == 0


def test_fan_out_delivers_independent_copies_to_every_subscription():
    """The core GCP-vs-SQS difference this emulator exists to demonstrate:
    one publish reaches every subscription, and each subscription's ack
    state is fully independent of the others."""
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub_a = topic.create_subscription("a")
    sub_b = topic.create_subscription("b")

    topic.publish(data=b"shared-event")

    assert sub_a.backlog_size() == 1
    assert sub_b.backlog_size() == 1

    (ack_id_a, msg_a) = sub_a.pull()[0]
    (ack_id_b, msg_b) = sub_b.pull()[0]
    assert msg_a.message_id == msg_b.message_id  # same logical message
    assert msg_a.data == msg_b.data == b"shared-event"

    # Acking on subscription A must not affect subscription B's own,
    # independent outstanding delivery of the same logical message.
    sub_a.ack(ack_id_a)
    assert sub_a.outstanding_count() == 0
    assert sub_b.outstanding_count() == 1
    sub_b.ack(ack_id_b)
    assert sub_b.outstanding_count() == 0


def test_ack_with_unknown_ack_id_raises():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1")
    with pytest.raises(AckIdInvalidError):
        sub.ack("not-a-real-ack-id")


def test_nack_with_unknown_ack_id_raises():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1")
    with pytest.raises(AckIdInvalidError):
        sub.nack("not-a-real-ack-id")


def test_nack_immediately_redelivers_message():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1", ack_deadline_seconds=100.0)
    topic.publish(data=b"retry-me")

    ack_id, message = sub.pull()[0]
    assert sub.backlog_size() == 0
    sub.nack(ack_id)
    # Even though the ack deadline is 100s out, nack must make it
    # redeliverable right now -- the real-Pub/Sub-specific behavior this
    # emulator models (module docstring point 3).
    redelivered = sub.pull()
    assert len(redelivered) == 1
    assert redelivered[0][1].message_id == message.message_id


def test_ack_deadline_expiry_without_ack_or_nack_redelivers():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1", ack_deadline_seconds=10.0)
    topic.publish(data=b"slow-consumer")

    t0 = 1_000.0
    pulled = sub.pull(now=t0)
    assert len(pulled) == 1
    # Not yet expired: re-pulling immediately should find nothing.
    assert sub.pull(now=t0 + 1.0) == []
    # After the deadline elapses, it becomes redeliverable again.
    redelivered = sub.pull(now=t0 + 11.0)
    assert len(redelivered) == 1


def test_delivery_attempt_increments_across_redeliveries():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1", ack_deadline_seconds=5.0)
    topic.publish(data=b"x")

    t0 = 0.0
    _, _ = sub.pull(now=t0)[0]
    assert sub._delivery_attempts and list(sub._delivery_attempts.values()) == [1]
    sub.pull(now=t0 + 6.0)  # expired -> redelivered -> attempt 2
    assert list(sub._delivery_attempts.values()) == [2]


def test_dead_letter_policy_forwards_after_max_delivery_attempts():
    backend = PubSubBackend()
    dlq_topic = backend.create_topic("dlq")
    dlq_sub = dlq_topic.create_subscription("dlq-sub")

    main_topic = backend.create_topic("main")
    main_sub = main_topic.create_subscription(
        "main-sub",
        ack_deadline_seconds=5.0,
        dead_letter_policy=DeadLetterPolicy(dlq_topic, max_delivery_attempts=2),
    )
    main_topic.publish(data=b"poison", attributes={"reason": "always-fails"})

    t = 0.0
    # Attempt 1: pull and let it expire without acking.
    main_sub.pull(now=t)
    t += 10.0
    # Attempt 2 (redelivery #1): this pull hits delivery_attempt == 2 ==
    # max_delivery_attempts, so the *next* expiry check dead-letters it
    # rather than redelivering a third time.
    main_sub.pull(now=t)
    t += 10.0
    dead_lettered = main_sub.requeue_expired(now=t)
    assert dead_lettered  # at least one message id dead-lettered

    assert main_sub.backlog_size() == 0
    assert dlq_sub.backlog_size() == 1
    dlq_ack_id, dlq_message = dlq_sub.pull()[0]
    assert dlq_message.data == b"poison"
    assert dlq_message.attributes == {"reason": "always-fails"}
    dlq_sub.ack(dlq_ack_id)


def test_dead_letter_policy_rejects_non_positive_max_attempts():
    backend = PubSubBackend()
    dlq_topic = backend.create_topic("dlq")
    with pytest.raises(PubSubError):
        DeadLetterPolicy(dlq_topic, max_delivery_attempts=0)


def test_pull_respects_max_messages():
    backend = PubSubBackend()
    topic = backend.create_topic("t1")
    sub = topic.create_subscription("s1")
    for i in range(5):
        topic.publish(data=f"msg-{i}".encode())
    first_batch = sub.pull(max_messages=2)
    assert len(first_batch) == 2
    assert sub.backlog_size() == 3
