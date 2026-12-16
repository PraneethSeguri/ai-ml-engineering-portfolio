"""A minimal local HTTP server emulating the slice of the SQS REST API this
project needs, standing in for real LocalStack's ``sqs`` service -- the same
role ``projects/04-aws-s3-storage-workflow/src/s3_emulator.py`` plays for S3.

Deliberately NOT a full SQS API implementation (no FIFO/dedup, no batch
operations, no AWS-style XML/``Action=``-query-param request encoding) --
only what this project's client (``sqs_client.py``) needs: create/list/
delete queue, send/receive/delete message, change visibility, get queue
attributes, and a redrive step. Real SQS/LocalStack speak AWS's
``Action=``-in-body query-protocol style; this emulator uses plain JSON
REST routes instead, which is why a hand-rolled client (not real boto3)
talks to it. See the project README for exactly what would change to point
this project at real LocalStack + boto3 instead.

Routes:
    PUT    /queues/<name>                     create a queue
    GET    /queues                            list all queue names
    DELETE /queues/<name>                     delete a queue
    GET    /queues/<name>/attributes          approximate message counts
    POST   /queues/<name>/messages            send a message
    GET    /queues/<name>/messages             receive messages (?max=)
    DELETE /queues/<name>/messages/<receipt>  delete (ack) a message
    POST   /queues/<name>/messages/<receipt>/visibility  change visibility
    POST   /queues/<name>/redrive              move overdrawn messages to DLQ
"""

from __future__ import annotations

from flask import Flask, jsonify, request

from .sqs_storage import (
    QueueError,
    SqsBackend,
)

_ERROR_STATUS = {
    "QueueAlreadyExists": 409,
    "AWS.SimpleQueueService.NonExistentQueue": 404,
    "ReceiptHandleIsInvalid": 400,
    "InvalidMessageContents": 400,
}


def create_app(backend: SqsBackend | None = None) -> Flask:
    app = Flask(__name__)
    app.config["backend"] = backend if backend is not None else SqsBackend()

    def _backend() -> SqsBackend:
        return app.config["backend"]

    def _error_response(exc: QueueError):
        status = _ERROR_STATUS.get(exc.error_code, 400)
        return jsonify({"error": exc.error_code, "message": exc.message}), status

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.put("/queues/<name>")
    def create_queue(name: str):
        payload = request.get_json(silent=True) or {}
        try:
            queue = _backend().create_queue(
                name,
                visibility_timeout=float(payload.get("visibility_timeout", 30.0)),
                max_receive_count=payload.get("max_receive_count"),
                dead_letter_queue_name=payload.get("dead_letter_queue_name"),
            )
        except QueueError as exc:
            return _error_response(exc)
        return jsonify({"name": queue.name, "created": True}), 200

    @app.get("/queues")
    def list_queues():
        return jsonify({"queues": _backend().list_queues()})

    @app.delete("/queues/<name>")
    def delete_queue(name: str):
        try:
            _backend().delete_queue(name)
        except QueueError as exc:
            return _error_response(exc)
        return jsonify({"name": name, "deleted": True}), 200

    @app.get("/queues/<name>/attributes")
    def queue_attributes(name: str):
        try:
            queue = _backend().get_queue(name)
        except QueueError as exc:
            return _error_response(exc)
        return jsonify(
            {
                "ApproximateNumberOfMessages": queue.approximate_number_of_messages(),
                "ApproximateNumberOfMessagesNotVisible": (
                    queue.approximate_number_of_messages_not_visible()
                ),
                "VisibilityTimeout": queue.visibility_timeout,
                "MaxReceiveCount": queue.max_receive_count,
                "DeadLetterQueue": (
                    queue.dead_letter_queue.name if queue.dead_letter_queue else None
                ),
            }
        )

    @app.post("/queues/<name>/messages")
    def send_message(name: str):
        try:
            queue = _backend().get_queue(name)
        except QueueError as exc:
            return _error_response(exc)
        payload = request.get_json(silent=True) or {}
        try:
            message_id = queue.send_message(
                body=payload.get("body", ""),
                attributes=payload.get("attributes"),
            )
        except QueueError as exc:
            return _error_response(exc)
        return jsonify({"message_id": message_id}), 200

    @app.get("/queues/<name>/messages")
    def receive_messages(name: str):
        try:
            queue = _backend().get_queue(name)
        except QueueError as exc:
            return _error_response(exc)
        max_number = int(request.args.get("max", 1))
        received = queue.receive_messages(max_number_of_messages=max_number)
        return jsonify(
            {
                "messages": [
                    {
                        "message_id": m.message_id,
                        "receipt_handle": m.receipt_handle,
                        "body": m.body,
                        "attributes": m.attributes,
                        "approximate_receive_count": m.approximate_receive_count,
                    }
                    for m in received
                ]
            }
        )

    @app.delete("/queues/<name>/messages/<receipt_handle>")
    def delete_message(name: str, receipt_handle: str):
        try:
            queue = _backend().get_queue(name)
            queue.delete_message(receipt_handle)
        except QueueError as exc:
            return _error_response(exc)
        return jsonify({"deleted": True}), 200

    @app.post("/queues/<name>/messages/<receipt_handle>/visibility")
    def change_visibility(name: str, receipt_handle: str):
        payload = request.get_json(silent=True) or {}
        try:
            queue = _backend().get_queue(name)
            queue.change_message_visibility(
                receipt_handle, float(payload.get("visibility_timeout", 30.0))
            )
        except QueueError as exc:
            return _error_response(exc)
        return jsonify({"updated": True}), 200

    @app.post("/queues/<name>/redrive")
    def redrive(name: str):
        try:
            queue = _backend().get_queue(name)
            moved_ids = queue.redrive_expired_overdraws()
        except QueueError as exc:
            return _error_response(exc)
        return jsonify({"moved_message_ids": moved_ids}), 200

    return app
