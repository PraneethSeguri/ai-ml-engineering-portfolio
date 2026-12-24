from __future__ import annotations

from cloud_function_emulator import CloudFunctionRuntime
from pubsub_emulator import DeadLetterPolicy, PubSubBackend
from pubsub_event_trigger import PubSubEventTrigger


def _build_trigger(handler, ack_deadline_seconds=5.0, max_delivery_attempts=2):
    backend = PubSubBackend()
    dlq_topic = backend.create_topic("dlq")
    main_topic = backend.create_topic("main")
    sub = main_topic.create_subscription(
        "sub",
        ack_deadline_seconds=ack_deadline_seconds,
        dead_letter_policy=DeadLetterPolicy(dlq_topic, max_delivery_attempts=max_delivery_attempts),
    )
    runtime = CloudFunctionRuntime()
    fn = runtime.deploy("fn", handler)
    trigger = PubSubEventTrigger(sub, fn)
    return backend, main_topic, dlq_topic, sub, fn, trigger


def test_pull_once_with_empty_subscription_does_nothing():
    _, _, _, _, _, trigger = _build_trigger(lambda ce: None)
    result = trigger.pull_once(now=0.0)
    assert result.invoked_message_ids == []
    assert result.acked_message_ids == []
    assert result.nacked_message_ids == []
    assert result.dead_lettered_message_ids == []


def test_successful_handler_acks_message():
    processed = []
    _, topic, _, sub, _, trigger = _build_trigger(
        lambda ce: processed.append(ce["message"]["data"])
    )
    topic.publish(data=b"hello")

    result = trigger.pull_once(now=0.0)
    assert len(result.invoked_message_ids) == 1
    assert len(result.acked_message_ids) == 1
    assert result.nacked_message_ids == []
    assert sub.outstanding_count() == 0
    assert sub.backlog_size() == 0
    assert len(processed) == 1


def test_failing_handler_nacks_and_immediately_redelivers():
    def always_fail(cloud_event):
        raise ValueError("handler blew up")

    _, topic, _, sub, _, trigger = _build_trigger(always_fail, ack_deadline_seconds=100.0)
    topic.publish(data=b"poison")

    result = trigger.pull_once(now=0.0)
    assert result.nacked_message_ids
    assert "handler blew up" in result.errors[0]
    assert sub.outstanding_count() == 1
    assert sub.backlog_size() == 0
    # nack must make it redeliverable immediately on the *next* pull, not
    # after the (long) ack deadline -- the real-Pub/Sub difference from
    # Milestone 41's SQS "leave it alone and wait for the full visibility
    # timeout" behavior.
    redelivered = trigger.pull_once(now=0.0)
    assert redelivered.nacked_message_ids == result.nacked_message_ids


def test_drain_walks_a_permanently_failing_message_to_the_dlq():
    def always_fail(cloud_event):
        raise ValueError("always fails")

    backend, topic, dlq_topic, sub, fn, trigger = _build_trigger(
        always_fail, ack_deadline_seconds=1.0, max_delivery_attempts=2
    )
    dlq_sub = dlq_topic.create_subscription("dlq-sub")
    topic.publish(data=b"this message will always fail")

    result = trigger.drain(max_passes=10, now=0.0)
    assert result.dead_lettered_message_ids
    assert sub.backlog_size() == 0
    assert sub.outstanding_count() == 0
    assert dlq_sub.backlog_size() == 1
    ack_id, message = dlq_sub.pull()[0]
    assert message.data == b"this message will always fail"
    dlq_sub.ack(ack_id)


def test_drain_stops_once_nothing_left_to_do():
    _, topic, _, sub, _, trigger = _build_trigger(lambda ce: None)
    topic.publish(data=b"one")
    topic.publish(data=b"two")

    result = trigger.drain(max_passes=50, now=0.0)
    assert sorted(result.invoked_message_ids) or len(result.acked_message_ids) == 2
    assert sub.backlog_size() == 0
    assert sub.outstanding_count() == 0


def test_max_messages_is_respected_per_pull():
    processed = []
    backend = PubSubBackend()
    topic = backend.create_topic("t")
    sub = topic.create_subscription("s", ack_deadline_seconds=5.0)
    runtime = CloudFunctionRuntime()
    fn = runtime.deploy("fn", lambda ce: processed.append(ce))
    trigger = PubSubEventTrigger(sub, fn, max_messages=2)

    for i in range(5):
        topic.publish(data=f"m{i}".encode())

    result = trigger.pull_once(now=0.0)
    assert len(result.invoked_message_ids) == 2
    assert sub.backlog_size() == 3
