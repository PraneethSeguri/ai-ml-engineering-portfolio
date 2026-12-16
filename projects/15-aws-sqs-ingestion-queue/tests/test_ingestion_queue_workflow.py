import json
import threading
import time

import pytest
from src.ingestion_queue_workflow import (
    enqueue_documents,
    process_available_messages,
    run_consumer_until_drained,
)
from src.queue_access import CORPUS
from src.sqs_client import SqsClient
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
def sqs(live_server):
    return SqsClient(endpoint_url=live_server)


def test_corpus_has_more_than_one_document():
    # Sanity-check the fixture this whole test file depends on, same
    # discipline Milestone 17's eval-set sync tests already established.
    assert len(CORPUS) >= 3


def test_enqueue_sends_one_message_per_document(sqs):
    queue_url = sqs.create_queue(QueueName="ingestion", VisibilityTimeout=30.0)["QueueUrl"]
    message_ids = enqueue_documents(sqs, queue_url, CORPUS)
    assert len(message_ids) == len(CORPUS)
    assert len(set(message_ids)) == len(message_ids)  # all unique
    attrs = sqs.get_queue_attributes(QueueUrl=queue_url)["Attributes"]
    assert attrs["ApproximateNumberOfMessages"] == len(CORPUS)


def test_process_available_messages_ingests_and_chunks_real_documents(sqs):
    queue_url = sqs.create_queue(QueueName="ingestion", VisibilityTimeout=30.0)["QueueUrl"]
    enqueue_documents(sqs, queue_url, CORPUS)
    result, chunks = process_available_messages(sqs, queue_url, max_chars=400)

    assert sorted(result.document_ids_ingested) == sorted(r["doc_id"] for r in CORPUS)
    assert result.chunks_produced == len(chunks)
    assert len(chunks) > 0
    # Every chunk's text must be a verbatim substring of its source
    # document's text -- the same content-preservation invariant
    # Milestone 16's own tests already require, re-verified here across
    # the queue boundary (JSON-serialize -> HTTP -> JSON-deserialize ->
    # chunk) to prove nothing got corrupted in transit.
    by_id = {r["doc_id"]: r["text"] for r in CORPUS}
    for chunk in chunks:
        assert chunk.text in by_id[chunk.doc_id]

    # Messages that succeeded must have been deleted (acked), not left
    # sitting in the queue.
    attrs = sqs.get_queue_attributes(QueueUrl=queue_url)["Attributes"]
    assert attrs["ApproximateNumberOfMessages"] == 0
    assert attrs["ApproximateNumberOfMessagesNotVisible"] == 0


def test_poison_message_is_not_deleted_and_is_redelivered(sqs):
    queue_url = sqs.create_queue(QueueName="ingestion", VisibilityTimeout=0.0)["QueueUrl"]
    # A message body that is valid JSON but fails Document validation
    # (missing text) -- a realistic "upstream producer sent a malformed
    # record" failure mode, not a contrived unparseable string.
    sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps({"doc_id": "bad-1", "title": "x", "source": "s"}))

    first_pass, first_chunks = process_available_messages(sqs, queue_url)
    assert first_pass.document_ids_ingested == []
    assert first_chunks == []
    # Not deleted -- still in the queue (visible again immediately since
    # visibility_timeout=0).
    attrs = sqs.get_queue_attributes(QueueUrl=queue_url)["Attributes"]
    assert attrs["ApproximateNumberOfMessages"] == 1

    second_pass, _ = process_available_messages(sqs, queue_url)
    assert second_pass.poison_message_retries == 1


def test_run_consumer_until_drained_dead_letters_a_permanently_poison_message(sqs):
    sqs.create_queue(QueueName="dlq")
    main_url = sqs.create_queue(
        QueueName="main",
        VisibilityTimeout=0.0,
        MaxReceiveCount=2,
        DeadLetterQueueName="dlq",
    )["QueueUrl"]
    # One good document, one permanently malformed one, enqueued together
    # -- the point is that the poison message must not block the good one.
    good_record = CORPUS[0]
    bad_record = {"doc_id": "bad-1", "title": "x", "source": "s"}  # no "text"
    enqueue_documents(sqs, main_url, [good_record, bad_record])

    result, chunks = run_consumer_until_drained(sqs, main_url, max_passes=5)

    assert result.document_ids_ingested == [good_record["doc_id"]]
    assert len(chunks) > 0
    assert result.dead_lettered_message_ids != []
    assert len(result.dead_lettered_message_ids) == 1

    # Confirm the real, original bad record landed in the DLQ for
    # inspection -- not a placeholder.
    dlq_url = f"{main_url.rsplit('/queues/', 1)[0]}/queues/dlq"
    dlq_messages = sqs.receive_message(QueueUrl=dlq_url, MaxNumberOfMessages=1)["Messages"]
    assert json.loads(dlq_messages[0]["Body"]) == bad_record
    assert dlq_messages[0]["MessageAttributes"]["OriginalQueue"] == "main"
    assert dlq_messages[0]["MessageAttributes"]["MovedToDlqReason"] == "MaxReceiveCountExceeded"

    # And the main queue is fully drained -- the poison message isn't
    # stuck looping there forever.
    main_attrs = sqs.get_queue_attributes(QueueUrl=main_url)["Attributes"]
    assert main_attrs["ApproximateNumberOfMessages"] == 0
    assert main_attrs["ApproximateNumberOfMessagesNotVisible"] == 0


def test_full_corpus_ingestion_via_drain_loop_produces_same_chunk_count_as_milestone_16(sqs):
    """Cross-check: running the whole real corpus through the queue +
    consumer must produce the identical chunk count Milestone 16's own
    direct (no-queue) chunking of the same corpus produces -- proving the
    queue layer adds reliability/scaling properties without silently
    changing *what* gets ingested.
    """
    # Flat-name imports, not `src.chunker`/`src.loader` -- see
    # `src/queue_access.py`'s module docstring for why (this project's
    # own package is also named `src`, so a `src.`-prefixed import here
    # would shadow Milestone 16's module instead of reaching it).
    from chunker import chunk_by_sentences
    from loader import load_builtin_corpus

    direct_chunk_count = sum(
        len(chunk_by_sentences(doc, max_chars=400)) for doc in load_builtin_corpus()
    )

    queue_url = sqs.create_queue(QueueName="ingestion", VisibilityTimeout=30.0)["QueueUrl"]
    enqueue_documents(sqs, queue_url, CORPUS)
    result, chunks = run_consumer_until_drained(sqs, queue_url, max_chars=400)

    assert result.chunks_produced == direct_chunk_count
    assert len(chunks) == direct_chunk_count
    assert sorted(result.document_ids_ingested) == sorted(r["doc_id"] for r in CORPUS)
