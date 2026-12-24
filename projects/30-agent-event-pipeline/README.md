# Milestone 41: AWS project #3 — Lambda-style event-driven pipeline triggered by the agent

## What this is, in plain language

Every agent milestone so far (31-40) answers one conversation turn and
returns — synchronously, on the same request. Milestone 40's HTTP API
hands a reply back the instant the agent finishes, and the rich data about
*how* it got that reply (which tool it used, whether it resolved a "that"
reference, how many trace steps it took) lives only inside that one
session's in-process objects. Nothing durable ever sees "turn 3 of session
X used the calculator and resolved a reference" — which is exactly the
kind of fact a real engineering team wants rolled up into usage dashboards,
without ever slowing down the reply the user is waiting on.

The standard AWS-native way to do that is an **event-driven pipeline**:
the moment a fact is known, publish a small event and move on; let a
separate, independently-scheduled piece of compute catch up on its own
time. This project builds exactly that pattern, end to end, using the two
AWS primitives real teams reach for first — **SQS** (a queue, already
built and tested in Milestone 26) and **Lambda** (a function invoked per
event, built fresh in this project) — connected by an **event source
mapping**, the AWS piece that actually watches a queue and triggers a
function per message.

Concretely, this project wires:

1. A real `TracedConversationalAgent` (Milestone 40, completely unchanged)
   answers a turn.
2. The turn's real result — which tool ran, whether a reference was
   resolved, how many trace events fired — is published as one JSON
   message onto a real SQS-style queue (Milestone 26's `SqsBackend`,
   completely unchanged).
3. An `EventSourceMapping` (new this project) polls that queue and
   invokes a registered **Lambda-style function** (also new this
   project) once per message.
4. That function's handler updates a real, aggregated `AnalyticsStore` —
   the durable (for this emulator's lifetime) side effect that proves the
   whole chain actually ran.
5. A message whose handler fails is **not** silently dropped — it is left
   un-deleted, becomes visible again after the queue's visibility
   timeout, gets retried, and — if it keeps failing past
   `max_receive_count` — is moved to a real dead-letter queue, using the
   exact redrive machinery Milestone 26 already built and tested. This
   project adds no new retry logic of its own; it reuses that machinery
   through the same `EventSourceMapping` abstraction a real AWS Lambda
   SQS trigger provides.

## Toolchain finding, re-checked directly (same discipline as every prior substitution)

```
$ python3 -c "import boto3"       -> ModuleNotFoundError
$ python3 -c "import localstack"  -> ModuleNotFoundError
```

Neither is installed, and this account's network allowlist still doesn't
reach PyPI — the same unchanged root cause behind every prior substitution
in this repo (Milestones 3, 5, 8-11, 13-14, 16-18, 21-22, 25, 29-30). Built
real, from-scratch emulators instead:

- **SQS**: not rebuilt — Milestone 26's `sqs_storage.SqsBackend`/`SqsQueue`
  is reused completely unchanged as the event transport.
- **Lambda**: new in this project (`lambda_emulator.py`). It mirrors the
  part of the real AWS Lambda invocation contract that matters here — a
  registered `handler(event, context) -> dict`, a `context` object with
  real `function_name`/`aws_request_id`/`get_remaining_time_in_millis()`,
  per-function invocation/success/error counters, and a handler exception
  surfaced (not swallowed) as `LambdaInvocationError` — plus an HTTP
  variant (`lambda_http_emulator.py`) that reuses the **real** AWS Lambda
  invoke path shape, `POST /2015-03-31/functions/<name>/invocations`, so a
  caller already speaking to real LocalStack's Lambda emulator would not
  need to change its request shape, only its base URL and the absence of
  real SigV4 signing.

If this project were pointed at real LocalStack + boto3 instead, only the
construction of the SQS/Lambda clients would change — `event_source_mapping.py`
and `agent_turn_events.py`'s handler logic would run unmodified, the same
property every prior AWS-emulator project in this repo (Milestones 10, 26)
documents.

## Architecture

```mermaid
flowchart TD
    USER["Caller: pipeline.handle_turn(message)"]

    subgraph AGENT["Milestone 40 — TracedConversationalAgent (unchanged)"]
        direction TB
        CA["ConversationalAgent<br/>(Milestone 37, memory)"]
        PA["PlanningAgent<br/>(Milestone 36)"]
        TT["TracedTool-wrapped<br/>Calculator / RAG tools"]
        TRACER[("Tracer<br/>(Milestone 38)")]
    end

    PUB["agent_turn_events.build_agent_turn_event()<br/>turn + trace -&gt; JSON"]

    subgraph SQS["Milestone 26 — SqsBackend (unchanged)"]
        direction TB
        QUEUE[("agent-turn-events queue<br/>visibility timeout + max_receive_count")]
        DLQ[("agent-turn-events-dlq")]
    end

    subgraph ESM["event_source_mapping.py — new this project"]
        direction TB
        REDRIVE["1. redrive_expired_overdraws()<br/>(before receiving)"]
        RECEIVE["2. receive_messages()"]
        INVOKE["3. function.invoke(event)"]
        DELETE["4a. success: delete_message()"]
        RETRY["4b. failure: leave undeleted<br/>(retried next poll)"]
    end

    subgraph LAMBDA["lambda_emulator.py — new this project"]
        direction TB
        FN["LambdaFunction<br/>agent-turn-analytics"]
        HANDLER["agent_turn_events.py handler<br/>parse_agent_turn_event + AnalyticsStore.record()"]
    end

    STORE[("AnalyticsStore<br/>tool_usage_counts, turns_per_session,<br/>reference_resolved_count, ...")]

    USER --> CA --> PA --> TT --> TRACER
    TRACER -->|"this turn's TracedTurnResult"| PUB
    PUB -->|"send_message(body=JSON)"| QUEUE
    QUEUE --> REDRIVE --> RECEIVE --> INVOKE
    INVOKE --> FN --> HANDLER --> STORE
    INVOKE -->|"success"| DELETE
    INVOKE -->|"LambdaInvocationError"| RETRY
    REDRIVE -->|"receive_count &gt;= max_receive_count"| DLQ
    STORE -->|"to_dict()"| USER
```

The key design decision, worth stating plainly: **no code in Milestones
31-38 or Milestone 26 was changed.** `AgentEventPipeline` (this project's
one new piece of glue) composes three untouched components — a
`TracedConversationalAgent`, an `SqsBackend` with a main queue + DLQ, and a
`LambdaRuntime` with one registered function — through the one new
abstraction, `EventSourceMapping`, that makes the composition
*event-driven* rather than three components that merely happen to coexist
in the same process.

## Implementation guide

### Running it

```bash
cd projects/30-agent-event-pipeline
python3 scripts/run_demo.py
```

This drives a real multi-turn conversation (including a "that"-reference
follow-up) end to end through the agent, the queue, and the Lambda-style
function, then separately forces a message to fail twice and walks it all
the way through to the dead-letter queue — printing (and saving to
`reports/agent_event_pipeline_demo_report.json`) each poll pass's real
invoked/succeeded/failed/redriven message IDs, the final analytics
snapshot, and the real DLQ message body at the end.

Following this repo's own flat-module `sys.path` convention (see
`agent_event_access.py`'s docstring), every module here imports its
siblings by their bare top-level name (`from agent_event_pipeline import
...`), not `from src.agent_event_pipeline import ...` — so scripts add
`src/` itself to `sys.path` (exactly as `scripts/run_demo.py` and every
`tests/` module in this project already do) rather than importing through
the `src.` package prefix.

### Running the tests

```bash
cd projects/30-agent-event-pipeline
python3 -m pytest tests/ -v
```

43/43 tests pass. Repo-wide (all 30 projects, `python3 scripts/ci_check.py`
from the repo root): lint clean, every project's suite green, secret scan
clean.

### Key design decisions and trade-offs

- **Redrive before receive, not after.** `EventSourceMapping.poll_once()`
  calls `queue.redrive_expired_overdraws()` *before* `receive_messages()`,
  reusing the exact ordering argument Milestone 26's own
  `run_consumer_until_drained` documents: a message that just hit
  `max_receive_count` is still invisible (its visibility timeout was just
  reset by the receive that pushed it over the limit), so checking for
  overdrawn messages before this pass's receive is what lets a
  permanently-failing message actually get diverted to the DLQ instead of
  being received indefinitely. `tests/test_event_source_mapping.py::
  test_repeated_failures_eventually_dead_letter_the_message` walks through
  all three polling passes explicitly (fail once, fail again, then get
  redriven) to pin this ordering down, not just assert the end state.
- **Synchronous `handle_turn`, not a background thread.** A real
  deployment would publish the event on the request path and let a
  separately-scheduled Lambda/event-source-mapping process the queue on
  its own time, fully decoupled from the request. `AgentEventPipeline.
  handle_turn()` calls `self.mapping.poll_once()` synchronously, in the
  same call, purely so the whole chain's effect (the real
  `AnalyticsStore` update) is deterministically observable in one call for
  testing, exactly the same "model it synchronously for testability, note
  what a real async deployment would change" discipline Milestone 16's
  Cloud Run-style autoscaling emulator already uses.
- **A real Lambda invoke failure is a thrown exception, not a status
  flag.** `LambdaFunction.invoke()` raises `LambdaInvocationError`
  (wrapping, not discarding, the handler's own exception) rather than
  returning an "ok: false" dict. This mirrors how a real boto3
  `lambda_client.invoke()` call distinguishes an invoke-level failure from
  a function-level one, and it's what lets `EventSourceMapping.poll_once()`
  use a plain `try/except` to decide "delete the message" vs. "leave it
  for retry" — the same control-flow shape a real SQS-to-Lambda event
  source mapping uses.
- **A malformed event is a real failure, not a swallowed one.**
  `agent_turn_events.parse_agent_turn_event()` raises `AgentTurnEventError`
  on bad JSON or missing fields, and the handler built by
  `build_agent_turn_analytics_handler` lets that exception propagate. A
  handler that quietly discarded a bad event would defeat the entire point
  of this milestone's dead-letter-queue path being real and testable —
  `tests/test_agent_turn_events.py::
  test_handler_raises_on_malformed_event_so_it_is_retried_not_dropped`
  proves the bad event is never silently recorded.
- **HTTP Lambda emulator reuses AWS's real invoke path, unlike the S3/SQS
  emulators.** Milestone 10's S3 emulator and Milestone 26's SQS emulator
  both invent plain JSON REST routes because the real AWS protocols they
  stand in for (XML/query-string-based) aren't natural HTTP-JSON to begin
  with. Lambda's invoke API genuinely *is* a simple JSON-body-in,
  JSON-body-out `POST`, so `lambda_http_emulator.py` reuses the real path,
  `POST /2015-03-31/functions/<name>/invocations`, verbatim.
- **Known limitation, stated honestly:** this emulator has no real
  concurrency control, cold starts, IAM, or the 15-minute real timeout
  enforcement — `LambdaContext.get_remaining_time_in_millis()` computes a
  real countdown from a real deadline, but nothing in this emulator
  actually kills a handler that overruns it. That's an explicit scope
  limit (this milestone is about the *event-driven trigger shape*, not a
  faithful sandboxed runtime), the same honest-scope discipline every
  emulator in this repo states about itself.

## Interview prep

**Q1: Walk me through what happens, end to end, when a user sends a
message to your agent in this pipeline.**
> The agent answers synchronously first — that's unchanged from Milestone
> 40, so the user's reply latency doesn't depend on anything downstream.
> Once the reply is ready, I build a small JSON event from the real
> `ConversationTurn` and the real trace events that turn produced — things
> like which tool ran, whether a "that" reference got resolved, how many
> trace steps fired — and publish it to an SQS-style queue. Then, in a real
> deployment, a separately-scheduled Lambda would be triggered by an event
> source mapping watching that queue; in my pipeline I drive that same
> polling step explicitly so I can assert on it in tests. The Lambda's
> handler parses the event and updates an aggregated analytics store. If
> anything downstream fails — the handler throws, the event is malformed —
> the user never sees it, because it's already off their critical path; the
> message just gets retried by the queue's own visibility-timeout
> mechanism.

**Q2: Why SQS + Lambda instead of just calling the analytics code directly
from the agent API?**
> Decoupling means a slow or temporarily broken analytics path can't slow
> down or break a conversation turn — the user's reply doesn't wait on it.
> It also gets you independent retry semantics for free: if the analytics
> handler throws, SQS's visibility timeout automatically makes the message
> visible again for a retry, and after enough failures it's dead-lettered
> instead of either silently lost or retried forever. A direct function
> call would need me to hand-roll all of that — try/except, a retry
> counter, somewhere to put permanently-failing items — exactly the
> machinery SQS already gives for free.

**Q3: How did you simulate retries and dead-lettering without waiting on
a real clock in your tests?**
> Every time-dependent method in this project — `receive_messages`,
> `redrive_expired_overdraws`, `EventSourceMapping.poll_once` — takes an
> injectable `now` parameter instead of calling `time.time()` directly.
> That's a pattern already established in Milestone 26's `SqsQueue`, so I
> reused it rather than inventing something new. My test for the
> dead-letter path calls `poll_once` three times with explicit,
> increasing `now` values that step past the visibility timeout each time,
> and asserts on the real outcome at each step — first a failure that
> leaves the message in the queue, then a second failure, then a redrive
> to the DLQ — rather than sleeping in the test or mocking the clock with
> a library.

**Q4: What's the difference between a Lambda invocation failing and the
function simply not existing, and why does that distinction matter here?**
> A function-not-found error means the invoke request itself couldn't be
> routed — that's a 404 in my HTTP emulator, mirroring how a real AWS SDK
> raises `ResourceNotFoundException` before ever running any code. A
> handler exception means the invoke request succeeded, but the code
> inside the function failed — real Lambda actually returns HTTP 200 with
> a `FunctionError` field set, not an error status, because from AWS's
> point of view the *service* did its job correctly. I kept that same
> distinction, because `EventSourceMapping` needs to be able to tell "this
> function doesn't exist, which is a real misconfiguration I'd want to
> surface loudly" apart from "this message's processing failed, which the
> SQS redrive machinery is already designed to handle gracefully."

**Q5: Your analytics store is in-process and in-memory. What would you
need to change to make this production-ready?**
> I'd swap `AnalyticsStore`'s internal dict-based counters for writes to a
> real datastore — something like DynamoDB with atomic counter updates, or
> a time-series store if I wanted per-interval rollups — behind the exact
> same `record(payload)` interface, so nothing in the handler itself would
> need to change. I'd also move `EventSourceMapping.poll_once()` from being
> called explicitly (which I did for testability) to a real, independently
> scheduled Lambda trigger — that's the one piece of this project that's
> deliberately synchronous today specifically so its effects are
> deterministic in a test, and it's the one piece a real deployment would
> make asynchronous.

**Q6: You reused Milestone 26's SQS code completely unchanged. How did you
make sure your new code actually integrates with it correctly, rather than
just looking compatible?**
> By testing against the real classes, not fakes, for everything in that
> dependency chain — `tests/test_event_source_mapping.py` constructs a
> real `SqsBackend`/`SqsQueue` with a real DLQ wired in, and
> `tests/test_agent_event_pipeline.py` drives a real
> `TracedConversationalAgent` (which itself cascades into seven earlier
> milestones) through the whole chain and asserts on genuine outcomes —
> the DLQ actually holding the original poison message body, the
> analytics store's counts actually matching what real turns produced.
> The only things I mocked were deliberately isolated unit-test doubles
> (a handler that always raises, to test the retry path cheaply) — never
> the integration seams themselves.
