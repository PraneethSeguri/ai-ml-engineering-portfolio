"""Integration tests for SqsClient against a *real* HTTP server (a real
socket, real TCP requests via the `requests` library) -- not the Flask
in-process test client, which test_sqs_emulator.py already covers. Same
discipline ``projects/04-aws-s3-storage-workflow/tests/test_s3_client.py``
already uses for S3.
"""
import threading
import time

import pytest
from src.sqs_client import SqsClient, SqsClientError
from src.sqs_emulator import create_app
from werkzeug.serving import make_server


class _ServerThread(threading.Thread):
    def __init__(self, app, host="127.0.0.1", port=0):
        super().__init__(daemon=True)
        self.server = make_server(host, port, app)
        self.port = self.server.server_port

    def run(self):
        self.server.serve_forever()

    def shutdown(self):
        self.server.shutdown()


@pytest.fixture
def live_server():
    app = create_app()
    thread = _ServerThread(app, port=0)
    thread.start()
    time.sleep(0.2)
    yield f"http://127.0.0.1:{thread.port}"
    thread.shutdown()


@pytest.fixture
def client(live_server):
    return SqsClient(endpoint_url=live_server)


def test_create_and_list_queues(client):
    resp = client.create_queue(QueueName="ingestion")
    assert resp["QueueUrl"].endswith("/queues/ingestion")
    listed = client.list_queues()
    assert listed["QueueUrls"] == [resp["QueueUrl"]]


def test_duplicate_queue_raises_client_error(client):
    client.create_queue(QueueName="ingestion")
    with pytest.raises(SqsClientError) as exc_info:
        client.create_queue(QueueName="ingestion")
    assert exc_info.value.error_code == "QueueAlreadyExists"
    assert exc_info.value.status_code == 409


def test_send_receive_delete_roundtrip(client):
    queue_url = client.create_queue(QueueName="ingestion")["QueueUrl"]
    send_resp = client.send_message(QueueUrl=queue_url, MessageBody="hello world")
    assert "MessageId" in send_resp

    recv_resp = client.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=1)
    messages = recv_resp["Messages"]
    assert len(messages) == 1
    assert messages[0]["Body"] == "hello world"
    assert messages[0]["ApproximateReceiveCount"] == 1

    client.delete_message(QueueUrl=queue_url, ReceiptHandle=messages[0]["ReceiptHandle"])
    attrs = client.get_queue_attributes(QueueUrl=queue_url)["Attributes"]
    assert attrs["ApproximateNumberOfMessages"] == 0
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == 0


def test_at_least_once_redelivery_over_real_http(client):
    queue_url = client.create_queue(QueueName="q", VisibilityTimeout=0.3)["QueueUrl"]
    client.send_message(QueueUrl=queue_url, MessageBody="not-yet-deleted")
    first = client.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=1)["Messages"][0]
    # Don't delete it -- simulate a crashed consumer. It should come back.
    time.sleep(0.4)
    redelivered = client.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=1)["Messages"]
    assert len(redelivered) == 1
    assert redelivered[0]["ApproximateReceiveCount"] == 2
    # The stale first receipt handle no longer works.
    with pytest.raises(SqsClientError):
        client.delete_message(QueueUrl=queue_url, ReceiptHandle=first["ReceiptHandle"])
    client.delete_message(QueueUrl=queue_url, ReceiptHandle=redelivered[0]["ReceiptHandle"])


def test_redrive_over_real_http(client):
    client.create_queue(QueueName="dlq")
    main_url = client.create_queue(
        QueueName="main",
        VisibilityTimeout=0.0,
        MaxReceiveCount=1,
        DeadLetterQueueName="dlq",
    )["QueueUrl"]
    client.send_message(QueueUrl=main_url, MessageBody="poison")
    client.receive_message(QueueUrl=main_url, MaxNumberOfMessages=1)
    moved = client.redrive(QueueUrl=main_url)
    assert len(moved["MovedMessageIds"]) == 1
    dlq_url = f"{main_url.rsplit('/queues/', 1)[0]}/queues/dlq"
    dlq_messages = client.receive_message(QueueUrl=dlq_url, MaxNumberOfMessages=1)["Messages"]
    assert dlq_messages[0]["Body"] == "poison"


def test_delete_queue_then_operations_raise_not_found(client):
    queue_url = client.create_queue(QueueName="temp")["QueueUrl"]
    client.delete_queue(QueueUrl=queue_url)
    with pytest.raises(SqsClientError) as exc_info:
        client.send_message(QueueUrl=queue_url, MessageBody="hi")
    assert exc_info.value.error_code == "AWS.SimpleQueueService.NonExistentQueue"
