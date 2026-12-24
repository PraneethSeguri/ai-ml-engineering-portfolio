"""Milestone 41: a local HTTP server emulating the slice of the real AWS
Lambda (and LocalStack's ``lambda`` service, which mirrors it) invoke API
this project needs -- same role as ``projects/04-aws-s3-storage-workflow/
src/s3_emulator.py`` for S3 and ``projects/15-aws-sqs-ingestion-queue/src/
sqs_emulator.py`` for SQS.

Unlike those two emulators (which invent plain JSON REST routes because
their underlying AWS protocol is non-HTTP/query-based), this one deliberately
reuses the **real** AWS Lambda invoke path shape --
``POST /2015-03-31/functions/<name>/invocations`` -- because that part of
Lambda's API genuinely is a simple JSON-body-in, JSON-body-out HTTP POST,
so matching it exactly is both easy and means a caller that already speaks
to real LocalStack's Lambda emulator (``awslocal lambda invoke`` under the
hood makes exactly this request) would not need to change its request
shape to talk to this one -- only the base URL and the absence of real
boto3 SigV4 signing (a local demo emulator, like every other one in this
repo, has no credentials to sign with).

Routes:
    GET  /health                                       liveness check
    GET  /2015-03-31/functions                          list registered functions
    POST /2015-03-31/functions/<name>/invocations        synchronous invoke
"""
from __future__ import annotations

from flask import Flask, jsonify, request
from lambda_emulator import FunctionNotFoundError, LambdaInvocationError, LambdaRuntime

_ERROR_STATUS = {
    "FunctionNotFoundError": 404,
}


def create_app(runtime: LambdaRuntime | None = None) -> Flask:
    app = Flask(__name__)
    app.config["runtime"] = runtime if runtime is not None else LambdaRuntime()

    def _runtime() -> LambdaRuntime:
        return app.config["runtime"]

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.get("/2015-03-31/functions")
    def list_functions():
        return jsonify({"functions": _runtime().list_functions()})

    @app.post("/2015-03-31/functions/<name>/invocations")
    def invoke(name: str):
        event = request.get_json(silent=True)
        if event is None:
            event = {}
        try:
            payload = _runtime().invoke(name, event)
        except FunctionNotFoundError as exc:
            return (
                jsonify({"FunctionError": "FunctionNotFoundError", "Message": str(exc)}),
                404,
            )
        except LambdaInvocationError as exc:
            # Real Lambda returns HTTP 200 with a "FunctionError" field for
            # a *handler* failure (the invoke itself succeeded; the code
            # inside the function didn't) -- status 4xx/5xx is reserved for
            # the invoke request itself being malformed/the service being
            # unavailable. Mirroring that distinction matters here because
            # ``event_source_mapping.py``'s HTTP-backed variant (and any
            # real consumer) must be able to tell "my function has a bug"
            # apart from "the function doesn't exist."
            return (
                jsonify(
                    {
                        "FunctionError": "Unhandled",
                        "errorType": type(exc.original).__name__,
                        "errorMessage": str(exc.original),
                    }
                ),
                200,
            )
        return jsonify(payload), 200

    return app
