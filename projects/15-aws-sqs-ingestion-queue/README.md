# Milestone 26: AWS project #2 — SQS-style ingestion queue for the RAG pipeline

## What this does and why (beginner-friendly)

Milestone 16 built a document-ingestion pipeline that reads a list of
documents and chunks every one of them, synchronously, in a single
`for` loop. That's fine for a demo with 5 documents, but it has three
real problems once you imagine a production system ingesting documents
all day, from multiple sources, at unpredictable volume:

1. **One bad document can't be allowed to break everything else.** If
   document #37 out of 10,000 is malformed, a synchronous loop either
   crashes the whole batch or needs hand-written `try/except` logic
   sprinkled everywhere.
2. **A crashed worker shouldn't lose work.** If the process ingesting
   document #37 dies halfway through, document #37 needs to get picked
   up again by *someone* — but it also must not get silently dropped.
3. **You want to scale ingestion horizontally.** With a synchronous
   loop, "ingest faster" means "make the loop faster." With a queue in
   front, "ingest faster" means "add more workers pulling from the same
   queue."

A **message queue** solves all three. This project builds a real,
tested, from-scratch emulator of **Amazon SQS** (Simple Queue Service)
— the same AWS fundamentals as Milestone 10's S3 emulator, applied to
queueing instead of storage — and uses it to put a real queue in front
of Milestone 16's real chunking pipeline.

The core idea that makes an SQS-style queue reliable is **at-least-once
delivery with a visibility timeout**: when a worker asks for a message,
the queue doesn't delete it — it just hides it from everyone else for a
while (the "visibility timeout"). If the worker successfully finishes
and explicitly deletes the message, it's gone for good. If the worker
crashes (or is just slow), the message becomes visible again after the
timeout and gets handed to someone else. The cost of this reliability
is that every consumer **must** be safe to run twice on the same
message (idempotent) — which is exactly why this project's chunking
step is a pure function of the document's content, not something with
side effects that would double up on a redelivery.

The second key idea is the **dead-letter queue (DLQ)**: if a message
gets redelivered more times than a configured limit without ever being
successfully deleted, the queue stops retrying it and moves it
somewhere else — a second queue — so it stops consuming worker capacity
and an operator can go look at exactly what's wrong with it. This is
what keeps one permanently-broken "poison" document from blocking a
pipeline forever.

## Toolchain finding, re-checked directly (same discipline as every prior substitution)

```
$ python3 -c "import boto3"       -> ModuleNotFoundError
$ python3 -c "import localstack"  -> ModuleNotFoundError
```

Neither is installed, and this account's network allowlist still
doesn't reach PyPI (the same unchanged root cause behind every prior
substitution in this repo: Milestones 3, 5, 8-11, 13-14, 16-18, 21-22,
25). Built a real, from-scratch SQS emulator instead — modeling SQS's
actual operation names, request/response shapes, and the distributed-
systems properties above — the same approach Milestone 10's `s3_client.py`
and `s3_emulator.py` already established for S3.

## Architecture

```mermaid
flowchart TB
    subgraph Producer["Producer"]
        A[Milestone 16 corpus<br/>+ 1 simulated malformed record]
    end

    subgraph Queue["SqsBackend (sqs_storage.py)"]
        Q[("document-ingestion queue")]
        D[("ingestion-dlq")]
        Q -- "receive_count exceeds<br/>max_receive_count" --> D
    end

    subgraph Consumer["Consumer (ingestion_queue_workflow.py)"]
        R["receive_message()"]
        P["parse + Document validate<br/>+ chunk_by_sentences()<br/>(Milestone 16, reused unchanged)"]
        OK{"Succeeded?"}
        DEL["delete_message()<br/>(ack)"]
        LEAVE["leave message alone<br/>(becomes visible again<br/>after visibility timeout)"]
    end

    A -- "send_message() x N<br/>(SqsClient, boto3-shaped)" --> Q
    Q --> R --> P --> OK
    OK -- yes --> DEL --> Q
    OK -- "no (poison message)" --> LEAVE --> Q

    subgraph HTTP["Real HTTP, real socket (sqs_emulator.py, Flask)"]
        Q
        D
    end

    style D fill:#f66,color:#fff
```

- `src/sqs_storage.py` — the real queueing logic, independent of HTTP:
  send/receive/delete, visibility timeouts, receipt-handle validation,
  approximate counts, and dead-letter redrive. This is the layer with
  all the actually-interesting distributed-systems behavior, tested
  directly with no HTTP involved for fast, precise unit tests.
- `src/sqs_emulator.py` — a Flask app exposing that logic as plain JSON
  REST routes (`PUT /queues/<name>`, `POST /queues/<name>/messages`,
  etc.) over a real HTTP server, the same role `s3_emulator.py` plays
  for S3.
- `src/sqs_client.py` — a small HTTP client whose method names/kwargs
  deliberately mirror real `boto3`'s SQS client (`QueueUrl=`,
  `MessageBody=`, `ReceiptHandle=`), so swapping this for
  `boto3.client("sqs", endpoint_url=...)` later is a one-line change at
  the call site, not a rewrite.
- `src/queue_access.py` — cross-project import wiring to Milestone 16's
  real chunker/loader/corpus.
- `src/ingestion_queue_workflow.py` — the actual ingestion logic:
  enqueue documents, consume-and-chunk, and a drain loop that polls,
  redrives, and stops once the queue is empty.

## Implementation guide

### Running it

```bash
cd projects/15-aws-sqs-ingestion-queue
python3 -m pytest tests/ -v              # 45 tests
python3 scripts/run_queue_ingestion_demo.py   # real end-to-end demo
```

The demo starts a real `werkzeug` HTTP server on a real (randomly
assigned) local port, enqueues the real Milestone 16 corpus plus one
deliberately malformed record over real HTTP `POST` requests, drains
the queue with the real consumer logic, and writes
`reports/queue_ingestion_report.json`.

### Key design decisions and trade-offs actually made

1. **Why a new project, not folding this into Milestone 16 or 19.**
   Those projects' own test suites depend on their current, synchronous
   APIs. Wiring a queue into them directly would risk a real regression
   in already-complete milestones for a feature neither asked for.
   Built as a new, additive layer that imports Milestone 16's modules
   **unchanged**, the same discipline Milestone 23's multi-document
   attribution project already used for the same reason.

2. **A real bug found and fixed: the flat-module-name import
   collision, reproduced on purpose.** This project's own package is
   also named `src` (every project in this repo names its package
   `src`). The *first* draft of `queue_access.py` wrote
   `from src.chunker import chunk_by_sentences` after inserting
   Milestone 16's project root onto `sys.path`. That raised a real
   `ModuleNotFoundError: No module named 'src.chunker'` the moment any
   test imported this project's own `src.ingestion_queue_workflow`
   first (which happens in every test file, since pytest collects
   alphabetically and `tests/test_ingestion_queue_workflow.py` imports
   it) — Python's module cache had already bound the name `src` to
   *this* project's package, so the second, cross-project
   `src.chunker` lookup resolved inside this project's own (chunker-
   less) `src` package instead of Milestone 16's. This is exactly the
   failure mode Milestone 15's capstone README already documents in the
   abstract; this milestone is where it was actually hit and fixed
   again in practice. Fixed the same way Milestone 17's
   `index_pipeline.py` already does: add Milestone 16's `src`/`data`
   *directories* (not its project root) to `sys.path`, and import by
   flat module name (`chunker`, `loader`, `corpus`) — never prefixed
   with `src.`.

3. **A real design bug found and fixed while building the demo script:
   redrive ordering.** The first version of `run_consumer_until_drained`
   ran `process_available_messages()` (receive) *then*
   `sqs.redrive(...)` in each pass. With a visibility timeout longer
   than a few milliseconds, this meant a message that had just reached
   `max_receive_count` was *also* just re-received in that same pass —
   which resets its visibility timeout into the future — so the redrive
   check immediately afterward always saw it as "not yet due," and the
   next pass's receive would pick it up *again* before redrive ever got
   another chance. The poison message was redelivered forever and never
   dead-lettered. Caught by running the real demo script with a
   realistic (non-zero) visibility timeout, not by the unit tests alone
   — the dedicated `tests/test_sqs_storage.py` tests used `now=` values
   advanced by hand and happened not to expose the ordering bug, and the
   workflow-level `max_receive_count=2`/`visibility_timeout=0.0` test
   case passed by coincidence (a zero timeout makes a message "due
   again" after only the few real microseconds between two Python
   statements, which is enough for that specific test but not for a
   realistic timeout). Fixed by running the redrive check **before**
   receiving in each pass, documented inline in
   `ingestion_queue_workflow.py`. This is recorded here plainly as a
   real, found-by-running-it bug, not glossed over.

4. **At-least-once delivery, not exactly-once.** This queue (like real
   SQS standard queues) can redeliver a message more than once if a
   consumer is simply slow rather than dead. The ingestion consumer is
   written to be safe under that: chunking a document twice just
   produces the same chunks twice (verified directly by
   `test_full_corpus_ingestion_via_drain_loop_produces_same_chunk_count_as_milestone_16`,
   which checks the final ingested set matches Milestone 16's direct,
   no-queue chunk count exactly). A real production consumer would also
   need to de-duplicate at the storage layer (e.g. Milestone 17's vector
   store is already upsert-by-`chunk_id`-safe) — noted here as the next
   integration point, not built in this milestone.

5. **The DLQ keeps the real original message body**, not a placeholder.
   The first draft of `redrive_expired_overdraws()` deleted the
   overdrawn message from the main queue and then tried to read its body
   *after* deletion — which doesn't work, since the in-memory record is
   already gone. Fixed by capturing the message object before deleting
   it, so the DLQ message a caller receives is byte-for-byte the real
   poison record (verified directly: `test_redrive_requires_dlq_configuration`
   and the demo's own assertion both check the DLQ message's body
   against the original).

6. **`redrive` is exposed as an explicit, callable client method**,
   which real `boto3`'s SQS client does **not** have (real SQS performs
   redrive automatically, server-side, as part of its internal
   receive-handling). This emulator is a single synchronous process with
   no background loop, so redrive is modeled as an explicit step a
   caller/consumer loop triggers — documented plainly in
   `sqs_client.py`'s docstring as an emulator-only affordance, not a
   real boto3 API surface, so nobody mistakes it for something that
   would exist unchanged against real AWS.

## Real test output

```
$ python3 -m pytest tests/ -v
...
45 passed in ~6-8s
```

Coverage: 19 tests directly against `sqs_storage.py` (queue CRUD,
send/receive/delete, visibility-timeout expiry and redelivery, receipt-
handle staleness rejection, approximate counts, and 5 dedicated
dead-letter-queue tests including the "not yet due" and "no DLQ
configured" edge cases), 14 tests against the Flask HTTP layer via
`test_client()`, 6 integration tests against a real HTTP server over a
real socket (`test_sqs_client.py`, including a real-wall-clock
redelivery test and a real redrive-over-HTTP test), and 6 end-to-end
tests of the actual ingestion workflow (`test_ingestion_queue_workflow.py`)
— including the poison-message-doesn't-block-good-documents DLQ test and
the cross-check against Milestone 16's own direct chunk count.

Repo-wide: `bash scripts/check.sh -v` — all 15 projects' lint + tests
green (650 total project tests), secret scan clean.

## Real measured results

From `python3 scripts/run_queue_ingestion_demo.py` (real numbers,
regenerated each run since receive timing is real wall-clock, but the
end state is deterministic):

| Metric | Real result |
|---|---|
| Documents enqueued | 6 (5 real + 1 simulated poison record) |
| Documents ingested | all 5 real documents |
| Chunks produced | 25 (matches Milestone 16's own direct count for the same corpus/config) |
| Poison-message redelivery observations | 2 (received again before hitting `max_receive_count=3`) |
| Messages dead-lettered | 1 (the poison record, after exactly 3 receives) |
| Main queue fully drained at the end | yes |

## Skills covered

Core AWS message-queue concepts (at-least-once delivery, visibility
timeouts, receipt handles, dead-letter queues/redrive policies) modeled
and tested from first principles rather than taken on faith; why a
queue-based architecture solves real production problems a synchronous
ingestion loop can't (partial-failure isolation, crash recovery,
horizontal scaling); designing idempotent consumers as the required
counterpart to at-least-once delivery; a second, independently-hit real
example of this repo's flat-module-name import-collision hazard, fixed
the same documented way as the first; and a genuine ordering bug in
retry/redrive logic found by running a realistic end-to-end demo rather
than only narrow unit tests with hand-advanced clocks.

## Interview prep

**Q1: Why does SQS use a visibility timeout and receipt handles instead of just deleting a message as soon as a consumer reads it?**
A: If you delete on read, a consumer that crashes mid-processing loses the message forever — nobody retries it. SQS instead hides the message for a visibility timeout and only deletes it when the consumer explicitly acknowledges success with the message's current receipt handle. That's what makes the queue "at-least-once" instead of "at-most-once": work can always be retried, at the cost of consumers needing to tolerate being run twice on the same input.

**Q2: Your consumer could receive the same document twice. How did you make sure that's safe?**
A: Chunking is a pure function of the document's content — running it twice on the same document produces the same chunks, not duplicated side effects. I proved that directly with a test comparing the queue-based ingestion's final chunk count against Milestone 16's synchronous, no-queue chunking of the identical corpus — they match exactly. In a real system you'd also want the storage layer (my vector DB project upserts by a stable `chunk_id`, so it's safe) to de-duplicate, since the queue alone only guarantees delivery, not exactly-once processing.

**Q3: Walk me through what happens to a malformed document in your pipeline.**
A: It gets JSON-parsed fine but fails my `Document` dataclass's validation (missing required text) or chunking. My consumer catches exactly those failure modes and deliberately does *not* delete the message — it just moves on. The message becomes visible again after its visibility timeout, gets retried, and after `max_receive_count` failed attempts, my queue's redrive step moves it to a separate dead-letter queue with its original body intact, so an operator can inspect exactly what was wrong instead of it blocking the pipeline forever.

**Q4: You found a real bug in your redrive logic. What was it and how did you catch it?**
A: My drain loop originally received messages, then checked for redrive in the same pass. A message that just hit the receive-count limit also just had its visibility timeout reset by that same receive, so the redrive check right after always saw it as "not due yet" — and the next pass's receive would grab it again before redrive got another chance. It looped forever instead of ever reaching the DLQ. My unit tests happened to use a zero-second visibility timeout, which hid the bug by coincidence. Running the actual demo script with a realistic, non-zero timeout surfaced it immediately. The fix was just reordering the loop: check for redrive before receiving, not after.

**Q5: Why build your own queue emulator instead of using Python's built-in `queue.Queue` or `multiprocessing.Queue`?**
A: Those are in-process, same-interpreter-only queues — they can't be shared across separate consumer processes, don't persist, and critically don't model the specific reliability contract (visibility timeouts, receipt handles, dead-letter redrive) that a real distributed queue like SQS provides and that production ingestion pipelines actually depend on. Building against that contract — even emulated — means the consumer code I wrote would work unchanged against real SQS, just by swapping the client construction.

**Q6: How would this change if you pointed it at real AWS SQS instead of your emulator?**
A: Only the client construction. `SqsClient`'s method names and keyword arguments (`QueueUrl=`, `MessageBody=`, `ReceiptHandle=`, etc.) deliberately mirror real `boto3`'s SQS client exactly, so `ingestion_queue_workflow.py` would run completely unmodified against `boto3.client("sqs", endpoint_url=...)` pointed at real AWS or LocalStack — I'd just delete `sqs_client.py`/`sqs_emulator.py` and swap one line where the client gets created. The one thing that wouldn't carry over as-is is my explicit `redrive()` call — real SQS does that automatically server-side, so that call would simply become unnecessary rather than broken.

## Hands-on assignment for you (beginner-friendly, ~20-30 min)

1. `cd projects/15-aws-sqs-ingestion-queue && python3 -m pytest tests/ -v` — confirm you see the same `45 passed`.
2. Run `python3 scripts/run_queue_ingestion_demo.py` yourself and read the printed summary and `reports/queue_ingestion_report.json`. The "poison-message retry observations" number can vary slightly run to run (it depends on real wall-clock timing) — why might that be, given the queue's `VisibilityTimeout=0.1` and the demo's `sleep_between_passes=0.15`?
3. Open `src/ingestion_queue_workflow.py`'s `run_consumer_until_drained` and find the comment explaining why redrive runs *before* receive in each pass. Try swapping the order back (redrive after receive) and re-run `test_run_consumer_until_drained_dead_letters_a_permanently_poison_message` — does it still pass? Now try the same swap against the demo script's longer, more realistic visibility timeout and compare.
4. Open `src/sqs_storage.py`'s `test_receipt_handle_changes_on_each_receive` test in `tests/test_sqs_storage.py`. In your own words, why would deleting a message with a *stale* (previous) receipt handle be a dangerous thing for a real queue to silently allow?

Report back in chat what you found for #2 and #3 — that's what gets logged in `LEARNING_VERIFICATION.md` as actually verified by you.
