from __future__ import annotations

import base64

import pytest
from cloud_function_emulator import (
    CloudFunctionInvocationError,
    CloudFunctionRuntime,
    build_cloud_event,
    decode_pubsub_message_data,
)


def test_build_cloud_event_base64_encodes_data():
    cloud_event = build_cloud_event(
        message_id="m1",
        data=b"hello world",
        attributes={"k": "v"},
        publish_time=123.0,
        subscription="projects/p/subscriptions/s",
    )
    raw_field = cloud_event["message"]["data"]
    assert raw_field != "hello world"  # must actually be encoded, not passed through
    assert base64.b64decode(raw_field) == b"hello world"
    assert cloud_event["message"]["messageId"] == "m1"
    assert cloud_event["message"]["attributes"] == {"k": "v"}
    assert cloud_event["subscription"] == "projects/p/subscriptions/s"
    assert cloud_event["_context"].id


def test_decode_pubsub_message_data_reverses_build_cloud_event():
    cloud_event = build_cloud_event(
        message_id="m1",
        data=b'{"hello": "world"}',
        attributes={},
        publish_time=1.0,
        subscription="sub",
    )
    decoded = decode_pubsub_message_data(cloud_event)
    assert decoded == b'{"hello": "world"}'


def test_deploy_and_invoke_success_updates_stats():
    runtime = CloudFunctionRuntime()
    seen = []
    fn = runtime.deploy("fn1", lambda ce: seen.append(ce))
    cloud_event = {"message": {"data": "x"}}
    fn.invoke(cloud_event)
    assert seen == [cloud_event]
    assert fn.stats.invocation_count == 1
    assert fn.stats.success_count == 1
    assert fn.stats.error_count == 0


def test_invoke_wraps_handler_exception_without_losing_it():
    runtime = CloudFunctionRuntime()

    def bad_handler(cloud_event):
        raise ValueError("boom")

    fn = runtime.deploy("fn1", bad_handler)
    with pytest.raises(CloudFunctionInvocationError) as exc_info:
        fn.invoke({"message": {"data": "x"}})
    assert isinstance(exc_info.value.original, ValueError)
    assert "boom" in str(exc_info.value)
    assert fn.stats.invocation_count == 1
    assert fn.stats.success_count == 0
    assert fn.stats.error_count == 1


def test_runtime_get_returns_deployed_function():
    runtime = CloudFunctionRuntime()
    fn = runtime.deploy("fn1", lambda ce: None)
    assert runtime.get("fn1") is fn


def test_runtime_get_missing_function_raises_keyerror():
    runtime = CloudFunctionRuntime()
    with pytest.raises(KeyError):
        runtime.get("does-not-exist")
