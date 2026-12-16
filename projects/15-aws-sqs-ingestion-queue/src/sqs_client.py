"""A small HTTP client whose method names and keyword arguments deliberately
mirror ``boto3``'s real ``SQS`` client (``boto3.client("sqs",
endpoint_url=...)`` pointed at LocalStack), the same convention
``projects/04-aws-s3-storage-workflow/src/s3_client.py`` already
established for S3 in this repo.

Real code using boto3 + LocalStack looks like::

    import boto3
    sqs = boto3.client("sqs", endpoint_url="http://localhost:4566")
    q = sqs.create_queue(QueueName="ingestion")["QueueUrl"]
    sqs.send_message(QueueUrl=q, MessageBody="hello")
    msgs = sqs.receive_message(QueueUrl=q, MaxNumberOfMessages=1)["Messages"]
    sqs.delete_message(QueueUrl=q, ReceiptHandle=msgs[0]["ReceiptHandle"])

Code using this project's emulator instead looks identical except for the
client construction::

    from src.sqs_client import SqsClient
    sqs = SqsClient(endpoint_url="http://localhost:5200")
    q = sqs.create_queue(QueueName="ingestion")["QueueUrl"]
    sqs.send_message(QueueUrl=q, MessageBody="hello")
    msgs = sqs.receive_message(QueueUrl=q, MaxNumberOfMessages=1)["Messages"]
    sqs.delete_message(QueueUrl=q, ReceiptHandle=msgs[0]["ReceiptHandle"])

``QueueUrl`` here is simply ``<endpoint_url>/queues/<name>`` (real SQS
queue URLs also just encode the queue's identity in a URL) so this
client's caller never has to separately track "queue name" vs. "queue
handle" -- the same simplification real SQS itself leans on.
"""

from __future__ import annotations

import requests


class SqsClientError(Exception):
    """Raised for any non-2xx response, carrying the emulator's error code."""

    def __init__(self, error_code: str, message: str, status_code: int):
        super().__init__(f"{error_code}: {message} (HTTP {status_code})")
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


class SqsClient:
    """boto3-shaped client for the local SQS emulator in ``sqs_emulator.py``."""

    def __init__(self, endpoint_url: str, timeout: float = 10.0):
        self.endpoint_url = endpoint_url.rstrip("/")
        self.timeout = timeout

    def _raise_for_error(self, resp: requests.Response) -> None:
        if resp.ok:
            return
        try:
            body = resp.json()
            error_code = body.get("error", "UnknownError")
            message = body.get("message", resp.text)
        except ValueError:
            error_code = "UnknownError"
            message = resp.text
        raise SqsClientError(error_code, message, resp.status_code)

    def _queue_name_from_url(self, queue_url: str) -> str:
        return queue_url.rstrip("/").rsplit("/queues/", 1)[-1]

    # ---- queue management -------------------------------------------------

    def create_queue(
        self,
        QueueName: str,
        VisibilityTimeout: float = 30.0,
        MaxReceiveCount: int | None = None,
        DeadLetterQueueName: str | None = None,
    ) -> dict:
        resp = requests.put(
            f"{self.endpoint_url}/queues/{QueueName}",
            json={
                "visibility_timeout": VisibilityTimeout,
                "max_receive_count": MaxReceiveCount,
                "dead_letter_queue_name": DeadLetterQueueName,
            },
            timeout=self.timeout,
        )
        self._raise_for_error(resp)
        return {"QueueUrl": f"{self.endpoint_url}/queues/{QueueName}"}

    def list_queues(self) -> dict:
        resp = requests.get(f"{self.endpoint_url}/queues", timeout=self.timeout)
        self._raise_for_error(resp)
        names = resp.json()["queues"]
        return {"QueueUrls": [f"{self.endpoint_url}/queues/{n}" for n in names]}

    def delete_queue(self, QueueUrl: str) -> dict:
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.delete(f"{self.endpoint_url}/queues/{name}", timeout=self.timeout)
        self._raise_for_error(resp)
        return {}

    def get_queue_attributes(self, QueueUrl: str) -> dict:
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.get(
            f"{self.endpoint_url}/queues/{name}/attributes", timeout=self.timeout
        )
        self._raise_for_error(resp)
        return {"Attributes": resp.json()}

    # ---- messages -----------------------------------------------------------

    def send_message(
        self, QueueUrl: str, MessageBody: str, MessageAttributes: dict | None = None
    ) -> dict:
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.post(
            f"{self.endpoint_url}/queues/{name}/messages",
            json={"body": MessageBody, "attributes": MessageAttributes or {}},
            timeout=self.timeout,
        )
        self._raise_for_error(resp)
        return {"MessageId": resp.json()["message_id"]}

    def receive_message(self, QueueUrl: str, MaxNumberOfMessages: int = 1) -> dict:
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.get(
            f"{self.endpoint_url}/queues/{name}/messages",
            params={"max": MaxNumberOfMessages},
            timeout=self.timeout,
        )
        self._raise_for_error(resp)
        messages = resp.json()["messages"]
        return {
            "Messages": [
                {
                    "MessageId": m["message_id"],
                    "ReceiptHandle": m["receipt_handle"],
                    "Body": m["body"],
                    "MessageAttributes": m["attributes"],
                    "ApproximateReceiveCount": m["approximate_receive_count"],
                }
                for m in messages
            ]
        }

    def delete_message(self, QueueUrl: str, ReceiptHandle: str) -> dict:
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.delete(
            f"{self.endpoint_url}/queues/{name}/messages/{ReceiptHandle}",
            timeout=self.timeout,
        )
        self._raise_for_error(resp)
        return {}

    def change_message_visibility(
        self, QueueUrl: str, ReceiptHandle: str, VisibilityTimeout: float
    ) -> dict:
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.post(
            f"{self.endpoint_url}/queues/{name}/messages/{ReceiptHandle}/visibility",
            json={"visibility_timeout": VisibilityTimeout},
            timeout=self.timeout,
        )
        self._raise_for_error(resp)
        return {}

    def redrive(self, QueueUrl: str) -> dict:
        """Not a real boto3 SQS method -- real AWS performs redrive
        automatically/server-side. Exposed here as an explicit, callable
        step because this emulator is a single synchronous process with no
        background redrive loop; documented plainly as an emulator-only
        affordance in the project README.
        """
        name = self._queue_name_from_url(QueueUrl)
        resp = requests.post(f"{self.endpoint_url}/queues/{name}/redrive", timeout=self.timeout)
        self._raise_for_error(resp)
        return {"MovedMessageIds": resp.json()["moved_message_ids"]}
