from __future__ import annotations

import json

import pytest
from lambda_emulator import LambdaRuntime
from lambda_http_emulator import create_app


def _echo_handler(event, context):
    return {"echo": event}


def _raising_handler(event, context):
    raise RuntimeError("handler exploded")


@pytest.fixture
def runtime() -> LambdaRuntime:
    rt = LambdaRuntime()
    rt.register("echo", _echo_handler)
    rt.register("boom", _raising_handler)
    return rt


@pytest.fixture
def client(runtime):
    app = create_app(runtime)
    app.config["TESTING"] = True
    return app.test_client()


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_list_functions(client):
    resp = client.get("/2015-03-31/functions")
    assert resp.status_code == 200
    assert resp.get_json() == {"functions": ["boom", "echo"]}


def test_invoke_real_aws_shaped_path_returns_handler_result(client):
    resp = client.post(
        "/2015-03-31/functions/echo/invocations",
        data=json.dumps({"hello": "world"}),
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.get_json() == {"echo": {"hello": "world"}}


def test_invoke_missing_body_defaults_to_empty_event(client):
    resp = client.post("/2015-03-31/functions/echo/invocations")
    assert resp.status_code == 200
    assert resp.get_json() == {"echo": {}}


def test_invoke_unknown_function_returns_404(client):
    resp = client.post(
        "/2015-03-31/functions/does-not-exist/invocations",
        data="{}",
        content_type="application/json",
    )
    assert resp.status_code == 404
    body = resp.get_json()
    assert body["FunctionError"] == "FunctionNotFoundError"


def test_invoke_handler_failure_returns_200_with_function_error(client, runtime):
    resp = client.post(
        "/2015-03-31/functions/boom/invocations",
        data="{}",
        content_type="application/json",
    )
    # Real Lambda: the *invoke request* succeeded (200); the function's own
    # code failed, reported via FunctionError in the body.
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["FunctionError"] == "Unhandled"
    assert body["errorType"] == "RuntimeError"
    assert "handler exploded" in body["errorMessage"]
    # The failure still counted against the function's real error counter.
    assert runtime.get_function("boom").error_count == 1
