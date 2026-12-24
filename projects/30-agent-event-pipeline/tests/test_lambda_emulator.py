from __future__ import annotations

import pytest
from lambda_emulator import (
    FunctionAlreadyRegisteredError,
    FunctionNotFoundError,
    LambdaInvocationError,
    LambdaRuntime,
)


def _echo_handler(event, context):
    return {"echo": event, "function_name": context.function_name}


def _raising_handler(event, context):
    raise ValueError("boom")


def _bad_return_handler(event, context):
    return "not a dict"


def test_register_and_invoke_returns_handler_result():
    runtime = LambdaRuntime()
    runtime.register("echo", _echo_handler)
    result = runtime.invoke("echo", {"a": 1})
    assert result == {"echo": {"a": 1}, "function_name": "echo"}


def test_context_carries_function_name_and_request_id():
    seen = {}

    def handler(event, context):
        seen["function_name"] = context.function_name
        seen["request_id"] = context.aws_request_id
        return {}

    runtime = LambdaRuntime()
    runtime.register("ctx-fn", handler)
    runtime.invoke("ctx-fn", {})
    assert seen["function_name"] == "ctx-fn"
    assert isinstance(seen["request_id"], str) and len(seen["request_id"]) > 0


def test_context_remaining_time_decreases_toward_zero_after_deadline():
    runtime = LambdaRuntime()
    fn = runtime.register("timeout-fn", _echo_handler, timeout_seconds=5.0)
    context_holder = {}

    def handler(event, context):
        context_holder["context"] = context
        return {}

    fn.handler = handler
    runtime.invoke("timeout-fn", {})
    context = context_holder["context"]
    remaining_now = context.get_remaining_time_in_millis()
    remaining_later = context.get_remaining_time_in_millis(now=__import__("time").time() + 100)
    assert remaining_later < remaining_now
    assert remaining_later == 0  # clamped, never negative


def test_register_duplicate_name_raises():
    runtime = LambdaRuntime()
    runtime.register("dup", _echo_handler)
    with pytest.raises(FunctionAlreadyRegisteredError):
        runtime.register("dup", _echo_handler)


def test_invoke_unknown_function_raises():
    runtime = LambdaRuntime()
    with pytest.raises(FunctionNotFoundError):
        runtime.invoke("does-not-exist", {})


def test_get_function_unknown_raises():
    runtime = LambdaRuntime()
    with pytest.raises(FunctionNotFoundError):
        runtime.get_function("nope")


def test_handler_exception_is_wrapped_not_swallowed():
    runtime = LambdaRuntime()
    runtime.register("boom-fn", _raising_handler)
    with pytest.raises(LambdaInvocationError) as excinfo:
        runtime.invoke("boom-fn", {})
    assert excinfo.value.function_name == "boom-fn"
    assert isinstance(excinfo.value.original, ValueError)
    assert "boom" in str(excinfo.value.original)


def test_handler_non_dict_return_counts_as_error():
    runtime = LambdaRuntime()
    fn = runtime.register("bad-return-fn", _bad_return_handler)
    with pytest.raises(LambdaInvocationError):
        runtime.invoke("bad-return-fn", {})
    assert fn.error_count == 1
    assert fn.success_count == 0


def test_invocation_counters_track_success_and_error_independently():
    runtime = LambdaRuntime()
    fn = runtime.register("counted-fn", _echo_handler)
    runtime.invoke("counted-fn", {})
    runtime.invoke("counted-fn", {})
    assert fn.invocation_count == 2
    assert fn.success_count == 2
    assert fn.error_count == 0

    runtime.register("counted-fail-fn", _raising_handler)
    for _ in range(3):
        try:
            runtime.invoke("counted-fail-fn", {})
        except LambdaInvocationError:
            pass
    failing_fn = runtime.get_function("counted-fail-fn")
    assert failing_fn.invocation_count == 3
    assert failing_fn.success_count == 0
    assert failing_fn.error_count == 3


def test_list_functions_sorted():
    runtime = LambdaRuntime()
    runtime.register("zeta", _echo_handler)
    runtime.register("alpha", _echo_handler)
    assert runtime.list_functions() == ["alpha", "zeta"]


def test_delete_function_removes_it():
    runtime = LambdaRuntime()
    runtime.register("temp", _echo_handler)
    runtime.delete_function("temp")
    with pytest.raises(FunctionNotFoundError):
        runtime.get_function("temp")


def test_delete_unknown_function_raises():
    runtime = LambdaRuntime()
    with pytest.raises(FunctionNotFoundError):
        runtime.delete_function("never-existed")


def test_to_dict_reflects_live_counters():
    runtime = LambdaRuntime()
    fn = runtime.register("dict-fn", _echo_handler)
    runtime.invoke("dict-fn", {})
    assert fn.to_dict() == {
        "name": "dict-fn",
        "invocation_count": 1,
        "success_count": 1,
        "error_count": 0,
    }
