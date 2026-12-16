"""The actual document-ingestion workflow this milestone asks for: enqueue
Milestone 16's real corpus documents as SQS messages, consume them with a
real chunking step, and prove the queue's at-least-once/visibility-timeout/
dead-letter machinery actually does its job under a real failure -- not
just that happy-path enqueue/dequeue works.

Why a *queue* in front of Milestone 16's ingestion pipeline at all, when
Milestone 16 already chunks the whole corpus synchronously in one call:
a queue decouples "a new document showed up" from "it got chunked and
indexed," which is what lets ingestion scale horizontally (many consumer
workers pulling from one queue), survive a consumer crashing mid-document
(the message just becomes visible again for someone else to retry), and
isolate one malformed document from blocking every other one (via the
dead-letter queue) -- none of which Milestone 16's synchronous loop over
a list can do.

Written entirely against ``sqs_client.SqsClient``'s boto3-shaped
``QueueUrl=``/``MessageBody=``/``ReceiptHandle=`` API, so it would run
unmodified against a real ``boto3.client("sqs", endpoint_url=...)``
pointed at real LocalStack or real AWS SQS -- only the client
construction in the caller would change (the same property
``projects/04-aws-s3-storage-workflow/src/workflow.py`` already
documents for S3).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from .queue_access import Document, DocumentValidationError, chunk_by_sentences
from .sqs_client import SqsClient, SqsClientError


@dataclass
class ConsumeResult:
    document_ids_ingested: list[str] = field(default_factory=list)
    chunks_produced: int = 0
    poison_message_retries: int = 0
    dead_lettered_message_ids: list[str] = field(default_factory=list)


def enqueue_documents(sqs: SqsClient, queue_url: str, records: list[dict]) -> list[str]:
    """Send one SQS message per raw document record (as JSON)."""
    message_ids = []
    for record in records:
        resp = sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps(record))
        message_ids.append(resp["MessageId"])
    return message_ids


def _parse_and_chunk(body: str, max_chars: int) -> tuple[Document, list]:
    """Everything that can fail for one message: JSON parse, Document
    validation, and chunking. Raising here (rather than catching broadly)
    is deliberate -- a message whose processing raises is left un-deleted,
    which is exactly what should happen to a genuinely malformed message
    (it gets redelivered, and eventually dead-lettered, instead of being
    silently dropped).
    """
    record = json.loads(body)
    document = Document(
        doc_id=record["doc_id"],
        title=record["title"],
        source=record["source"],
        text=record["text"],
    )
    chunks = chunk_by_sentences(document, max_chars=max_chars)
    return document, chunks


def process_available_messages(
    sqs: SqsClient,
    queue_url: str,
    max_chars: int = 400,
    max_number_of_messages: int = 10,
) -> tuple[ConsumeResult, list]:
    """One consumer pass: receive whatever's currently visible, process
    each message, delete the ones that succeeded. A message that fails to
    parse/validate/chunk is deliberately left alone (not deleted) so the
    queue's own visibility-timeout/redrive machinery handles it -- this
    function never calls ``redrive_expired_overdraws`` itself, so repeated
    calls here model repeated worker poll cycles, and the caller's loop
    decides when a redrive sweep runs, same as a real SQS consumer and a
    separate DLQ-redrive process would be two independent loops.
    """
    result = ConsumeResult()
    all_chunks: list = []
    resp = sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=max_number_of_messages)
    for message in resp["Messages"]:
        try:
            document, chunks = _parse_and_chunk(message["Body"], max_chars=max_chars)
        except (json.JSONDecodeError, KeyError, DocumentValidationError, ValueError):
            # Poison message: leave it un-deleted. If this is a repeat
            # receive (ApproximateReceiveCount > 1), it's already been
            # retried at least once.
            if message["ApproximateReceiveCount"] > 1:
                result.poison_message_retries += 1
            continue
        sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
        result.document_ids_ingested.append(document.doc_id)
        result.chunks_produced += len(chunks)
        all_chunks.extend(chunks)
    return result, all_chunks


def run_consumer_until_drained(
    sqs: SqsClient,
    queue_url: str,
    max_chars: int = 400,
    max_passes: int = 10,
    sleep_between_passes: float = 0.0,
) -> tuple[ConsumeResult, list]:
    """Repeatedly poll + redrive until the queue has no more visible
    messages and nothing is waiting to become visible again, or
    ``max_passes`` is hit (a real safety bound -- a genuinely permanently-
    stuck poison message should be dead-lettered, not looped on forever).
    """
    aggregate = ConsumeResult()
    all_chunks: list = []
    for _ in range(max_passes):
        # Redrive BEFORE receiving, not after. A message that has just
        # hit `max_receive_count` is still invisible (its visibility
        # timeout was just reset by that same receive), so it would never
        # look "due" to a redrive check running right after a receive in
        # the same pass -- the next receive would simply pick it up again
        # first and push its due time further out, starving the redrive
        # check forever. Checking for overdrawn-and-due messages *first*,
        # before this pass's receive can touch them again, is what lets a
        # message that's actually over its limit get diverted instead of
        # being received indefinitely.
        try:
            redrive_resp = sqs.redrive(QueueUrl=queue_url)
        except SqsClientError:
            redrive_resp = {"MovedMessageIds": []}
        aggregate.dead_lettered_message_ids.extend(redrive_resp["MovedMessageIds"])

        pass_result, pass_chunks = process_available_messages(
            sqs, queue_url, max_chars=max_chars
        )
        aggregate.document_ids_ingested.extend(pass_result.document_ids_ingested)
        aggregate.chunks_produced += pass_result.chunks_produced
        aggregate.poison_message_retries += pass_result.poison_message_retries
        all_chunks.extend(pass_chunks)

        attrs = sqs.get_queue_attributes(QueueUrl=queue_url)["Attributes"]
        nothing_left = (
            attrs["ApproximateNumberOfMessages"] == 0
            and attrs["ApproximateNumberOfMessagesNotVisible"] == 0
        )
        if nothing_left:
            break
        if sleep_between_passes:
            time.sleep(sleep_between_passes)
    return aggregate, all_chunks
