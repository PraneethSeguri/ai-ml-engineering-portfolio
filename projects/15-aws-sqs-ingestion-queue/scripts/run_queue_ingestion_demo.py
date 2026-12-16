"""Real, runnable demonstration of the SQS-emulated document-ingestion
queue: starts a real HTTP server (a real socket), enqueues the real
Milestone 16 corpus plus one deliberately malformed "poison" document,
drains the queue with the real consumer, and proves (not just asserts in
a unit test) that:

1. Every well-formed document gets ingested and chunked exactly once.
2. The poison document gets retried up to the queue's redrive policy,
   then moved to a dead-letter queue -- WITHOUT blocking the good
   documents behind it.
3. The DLQ holds the real original poison message body, so an operator
   could actually inspect what broke.

Run from this project's root:
    python3 scripts/run_queue_ingestion_demo.py

Writes `reports/queue_ingestion_report.json`.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.ingestion_queue_workflow import enqueue_documents, run_consumer_until_drained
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


POISON_RECORD = {
    "doc_id": "poison-doc-001",
    "title": "Malformed upstream record",
    "source": "simulated-bad-producer",
    # Deliberately missing "text" -- the real failure mode this demo
    # exists to prove the queue handles gracefully: a producer upstream
    # sent a record that fails Document validation.
}


def main() -> None:
    server_thread = _ServerThread(create_app())
    server_thread.start()
    time.sleep(0.2)
    endpoint_url = f"http://127.0.0.1:{server_thread.port}"
    print(f"Emulated SQS server running at {endpoint_url}")

    try:
        sqs = SqsClient(endpoint_url=endpoint_url)

        sqs.create_queue(QueueName="ingestion-dlq")
        main_queue_url = sqs.create_queue(
            QueueName="document-ingestion",
            VisibilityTimeout=0.1,  # short on purpose so this demo redelivers fast
            MaxReceiveCount=3,
            DeadLetterQueueName="ingestion-dlq",
        )["QueueUrl"]

        all_records = list(CORPUS) + [POISON_RECORD]
        message_ids = enqueue_documents(sqs, main_queue_url, all_records)
        print(f"\nEnqueued {len(message_ids)} messages ({len(CORPUS)} real documents + 1 poison record).")

        print("\nDraining the queue (real HTTP calls to the real emulator)...")
        result, chunks = run_consumer_until_drained(
            sqs,
            main_queue_url,
            max_chars=400,
            max_passes=15,
            # Sleep between passes so the queue's short visibility timeout
            # actually elapses in real wall-clock time before the next
            # poll -- otherwise the poison message would never become due
            # for redelivery/redrive within this script's run.
            sleep_between_passes=0.15,
        )

        print("  passes run: up to 15 (loop exits early once fully drained)")
        print(f"  documents ingested: {sorted(result.document_ids_ingested)}")
        print(f"  chunks produced: {result.chunks_produced}")
        print(f"  poison-message retry observations: {result.poison_message_retries}")
        print(f"  messages dead-lettered: {result.dead_lettered_message_ids}")

        dlq_url = f"{endpoint_url}/queues/ingestion-dlq"
        dlq_attrs = sqs.get_queue_attributes(QueueUrl=dlq_url)["Attributes"]
        dlq_messages = []
        if dlq_attrs["ApproximateNumberOfMessages"] > 0:
            received = sqs.receive_message(QueueUrl=dlq_url, MaxNumberOfMessages=10)["Messages"]
            dlq_messages = [
                {"body": json.loads(m["Body"]), "attributes": m["MessageAttributes"]}
                for m in received
            ]
        print(f"\nDead-letter queue now holds {len(dlq_messages)} message(s):")
        for m in dlq_messages:
            print(f"  {m['body']['doc_id']!r} -- reason={m['attributes'].get('MovedToDlqReason')}")

        main_attrs = sqs.get_queue_attributes(QueueUrl=main_queue_url)["Attributes"]

        # Raise, don't `assert` -- a bare assert can be stripped under
        # `python -O`, and ruff's `S101` rule flags it outside tests/ for
        # exactly that reason (same fix already applied in Milestone 21's
        # `run_langchain_demo.py`).
        if sorted(result.document_ids_ingested) != sorted(r["doc_id"] for r in CORPUS):
            raise RuntimeError("every real document must have been ingested despite the poison record")
        if not (len(dlq_messages) == 1 and dlq_messages[0]["body"]["doc_id"] == "poison-doc-001"):
            raise RuntimeError("the poison record must end up in the DLQ, with its real original body")
        if main_attrs["ApproximateNumberOfMessages"] != 0:
            raise RuntimeError("the main queue must be fully drained -- nothing stuck looping forever")
        print("\nAll assertions passed: good documents ingested, poison record isolated to the DLQ, queue drained.")

        report = {
            "documents_enqueued": len(all_records),
            "documents_ingested": sorted(result.document_ids_ingested),
            "chunks_produced": result.chunks_produced,
            "poison_message_retries_observed": result.poison_message_retries,
            "dead_lettered_message_ids": result.dead_lettered_message_ids,
            "dlq_contents": dlq_messages,
            "main_queue_drained": main_attrs["ApproximateNumberOfMessages"] == 0
            and main_attrs["ApproximateNumberOfMessagesNotVisible"] == 0,
        }
        reports_dir = os.path.join(os.path.dirname(__file__), "..", "reports")
        os.makedirs(reports_dir, exist_ok=True)
        report_path = os.path.join(reports_dir, "queue_ingestion_report.json")
        with open(report_path, "w") as f:
            json.dump(report, f, indent=2)
        print(f"\nWrote {os.path.abspath(report_path)}")
    finally:
        server_thread.shutdown()


if __name__ == "__main__":
    main()
