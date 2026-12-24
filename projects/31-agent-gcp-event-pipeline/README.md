# Milestone 42: GCP project #3 — equivalent event-driven/serverless piece (Pub/Sub + Cloud Functions) for the agent pipeline

## What this does and why (beginner-friendly)

Milestone 41 (`projects/30-agent-event-pipeline/`) wired the real
conversational agent built across Milestones 36–40 into an AWS-style
event-driven pipeline: every time the agent answers a turn, it publishes a
small fact about that turn ("used the calculator," "resolved a 'that'
reference") onto an SQS-style queue, and a Lambda-style function picks it
up and aggregates it into usage analytics — decoupled from the user's
actual reply, so a slow or broken analytics consumer can never make the
conversation itself slower or less reliable.

This milestone builds the **same real workload** again, but over **Google
Cloud's own native event-driven primitives** instead of AWS's: **Pub/Sub**
(the message transport) and **Cloud Functions** (the thing that reacts to
a message). The point isn't to repeat Milestone 41 for its own sake — it's
to demonstrate, with real passing tests, the one thing GCP's model can do
that AWS's single-consumer queue genuinely cannot do as simply:

- **SQS is point-to-point.** One queue, one logical set of competing
  consumers. If you want two independent teams to each process every
  message their own way (say, a usage-analytics team and a
  compliance-audit team), you need a second queue and a second publish
  call, or an SNS topic layered in front of two SQS queues.
- **Pub/Sub is natively fan-out.** One topic can have many independent
  **subscriptions**, and a single `publish()` call delivers an independent
  copy of the message to *every* subscription — each with its own
  acknowledgment state, its own retry count, its own dead-letter policy.
  Nothing else has to change for a second consumer to exist.

This project builds that for real: the agent publishes **once** per turn,
and **two** independent, real Cloud-Function-style consumers each process
every single turn — one aggregating analytics, the other keeping an
untouched, append-only audit log — proven in a real, passing test
(`test_fan_out_means_one_publish_reaches_both_independent_consumers`) and a
real demo run, not just asserted in this README.

## Toolchain substitution — documented honestly, same discipline as every prior milestone

Checked, in this exact order, before building a substitute (matching every
prior AWS/GCP milestone — 10, 11, 26, 27, 41):

```
$ python3 -c "import google.cloud.pubsub_v1"
ModuleNotFoundError: No module named 'google.cloud'
$ python3 -c "import google.cloud"
ModuleNotFoundError: No module named 'google.cloud'
```

No network access to PyPI in this environment to install
`google-cloud-pubsub` or `functions-framework` either (confirmed again
this session). GCP Pub/Sub's official local emulator is also not a Python
package — it ships as a Java jar bundled with the `gcloud` CLI
(`gcloud beta emulators pubsub start`), which this offline environment
cannot download or run. So, exactly as every prior cloud milestone in this
repo has done, this milestone builds a **real, tested, from-scratch
emulator** instead of a toy stand-in — modeling the actual documented
mechanics (fan-out, ack deadlines, explicit `nack`, delivery-attempt-based
dead-lettering, the real base64-encoded CloudEvent envelope a Pub/Sub-
triggered Cloud Function receives) rather than inventing a simplified API.
See `src/pubsub_emulator.py` and `src/cloud_function_emulator.py`'s module
docstrings for the specific real-GCP behaviors each line reproduces, with
the source of truth cited.

## Architecture

```mermaid
flowchart TD
    subgraph Agent["Reused unchanged: Milestones 36-40"]
        A[TracedConversationalAgent]
    end

    A -->|"agent.send(message)"| P["AgentGcpEventPipeline.handle_turn()"]
    P -->|"build_agent_turn_event()\n(JSON, cloud-agnostic,\nreused from Milestone 41)"| T["Pub/Sub Topic\nagent-turn-events"]

    T -->|fan-out copy 1| SA["Subscription\nagent-turn-analytics-sub"]
    T -->|fan-out copy 2| SB["Subscription\nagent-turn-audit-log-sub"]

    SA --> TA["PubSubEventTrigger"]
    SB --> TB["PubSubEventTrigger"]

    TA -->|"CloudEvent\n(base64 message.data)"| FA["Cloud Function\nagent-turn-analytics"]
    TB -->|"CloudEvent\n(base64 message.data)"| FB["Cloud Function\nagent-turn-audit-log"]

    FA -->|record| StoreA[("GcpAnalyticsStore\ntool usage, ref-resolution,\ntrace error counts")]
    FB -->|record| StoreB[("AuditLogStore\nraw, untouched,\nappend-only events")]

    FA -.->|"handler exception\n-> nack()"| SA
    FB -.->|"handler exception\n-> nack()"| SB
    SA -.->|"max_delivery_attempts\nexceeded"| DLQ["Dead-letter Topic\nagent-turn-events-dlq"]
    SB -.->|"max_delivery_attempts\nexceeded"| DLQ
```

### Components (all new this milestone, `src/`)

- `pubsub_emulator.py` — `PubSubBackend` / `Topic` / `Subscription` /
  `DeadLetterPolicy`: real fan-out (one publish → every subscription gets
  an independent copy), per-subscription ack deadlines, immediate `nack()`
  (a real, distinct Pub/Sub RPC with no SQS equivalent), and
  delivery-attempt-based dead-lettering to a configurable dead-letter
  *topic* (dead letters are themselves just a regular topic in real GCP,
  not a special queue type — modeled faithfully here).
- `cloud_function_emulator.py` — `CloudFunction` / `CloudFunctionRuntime`:
  the real 2nd-gen, Pub/Sub-triggered Cloud Functions contract
  (`handler(cloud_event) -> None`), including the real, documented,
  interview-relevant gotcha that Pub/Sub message bodies arrive
  **base64-encoded** inside the CloudEvent (`decode_pubsub_message_data`
  reverses it).
- `pubsub_event_trigger.py` — `PubSubEventTrigger`: pulls from a
  subscription, builds the real CloudEvent envelope, invokes the function,
  and explicitly **acks on success / nacks on failure** — nack, not merely
  "leave it alone," because GCP exposes that as a first-class, immediate
  operation unlike SQS.
- `agent_gcp_access.py` — cross-project `sys.path` wiring, reusing
  Milestone 40's real agent and Milestone 41's real, unchanged
  `build_agent_turn_event`/`parse_agent_turn_event` JSON shape (the
  *payload* is cloud-agnostic; only the *transport* envelope differs).
- `agent_turn_events_gcp.py` — the two Cloud Function handlers
  (`GcpAnalyticsStore`, `AuditLogStore`) and the base64-decode step that
  turns a raw CloudEvent back into that same JSON payload.
- `agent_gcp_event_pipeline.py` — `AgentGcpEventPipeline`: the end-to-end
  wiring — one agent, one topic, two subscriptions, two deployed
  functions, two triggers, one shared dead-letter topic.

## Implementation guide

### Run it

```bash
cd projects/31-agent-gcp-event-pipeline
python3 -m pytest tests/ -v          # 44 tests
python3 scripts/run_demo.py          # writes reports/agent_gcp_event_pipeline_demo_report.json
```

### Real test output

```
44 passed in 0.12s
```

Breakdown: 17 tests on the Pub/Sub emulator (fan-out independence, ack
deadlines, explicit nack, dead-letter policy and its validation), 6 on the
Cloud Function emulator (base64 round-trip, exception wrapping), 6 on the
event trigger (ack/nack/dead-letter walk, including a bounded `drain()`
loop), 9 on the two Cloud Function handlers (independent stores, malformed
event rejection, `save_json`), and 6 integration tests on the full
pipeline against the real agent — including a forced failure on *each* of
the two independent subscriptions walked all the way to a real
dead-letter-topic message.

### Real demo output (an actual run, not a hypothetical)

The 3-turn conversation (including a real "that"-reference resolution
turn) ends with **both** stores independently reflecting all 3 turns from
a single publish each:

```json
"final_analytics": {"total_turns_processed": 3, "reference_resolved_count": 1, ...},
"final_audit_log": {"entry_count": 3, "entries": [...]}
```

The forced-failure walkthrough (`max_delivery_attempts=2`) shows the exact
real sequence: pass 1 invokes and nacks, pass 2 invokes and nacks again
(now at `delivery_attempt=2`), pass 3 invokes nothing but dead-letters the
message — and the dead-letter topic really holds
`"this message will always fail"`, pulled back out and verified byte-for-
byte in the test and the demo both.

### Key design decisions and trade-offs

1. **A genuinely new emulator, not a renamed copy of Milestone 41's SQS
   one.** Pub/Sub's actual delivery model (fan-out, ack deadlines keyed
   per-subscription rather than per-queue, an explicit `nack` RPC,
   delivery-attempt-keyed dead-lettering to a topic) is different enough
   from SQS's that copying classes and renaming them would have produced
   code that *looks* GCP-flavored but doesn't actually teach GCP's real
   semantics. Every difference called out in `pubsub_emulator.py`'s module
   docstring is backed by a dedicated test.
2. **Two independent consumers, not one.** This is the one piece of this
   milestone that is *not* mirrored from Milestone 41 at all — it exists
   specifically to prove Pub/Sub's fan-out advantage with real, running
   code rather than only asserting it in prose.
3. **`handle_turn()` is still synchronous for testability**, exactly like
   Milestone 41's `AgentEventPipeline.handle_turn()` — a real deployment
   would let Cloud Functions' own infrastructure schedule each
   subscription's consumer independently and asynchronously. Documented
   here, not glossed over, as the one deliberately simplified piece.
4. **The payload JSON shape is reused unchanged from Milestone 41**
   (`build_agent_turn_event`/`parse_agent_turn_event`), not reimplemented.
   This is a deliberate demonstration that a well-designed event payload
   is cloud-agnostic; only the transport envelope around it (plain string
   vs. base64-encoded CloudEvent) needs to differ.
5. **Nack over Lambda-style "leave it alone."** Milestone 41's SQS mapping
   simply omits deleting a failed message and lets the queue's own
   visibility timeout do the rest. This milestone's trigger calls
   `subscription.nack()` explicitly on a handler failure, because that is
   what the real Pub/Sub client library contract expects a well-behaved
   subscriber to do, and because it's the only way to get *immediate*
   redelivery rather than waiting out a long ack deadline.

## Interview prep

**Q1: Why would a team pick Pub/Sub over SQS for an event that multiple
independent downstream systems need to react to?**
> With SQS, a message is consumed by whichever single logical set of
> workers is polling that one queue — if I want two independent teams
> (say, analytics and audit/compliance) to each see every event their own
> way, I either publish twice, or I put an SNS topic in front of two SQS
> queues. Pub/Sub gives me that fan-out natively: one topic, N
> subscriptions, one publish call reaches all of them, each with
> completely independent ack state and retry behavior. I actually built
> and tested that in this project — one `topic.publish()` call updates two
> totally independent stores, and acking one subscription's copy of a
> message never touches the other's.

**Q2: What's a documented GCP-specific gotcha you had to handle when
writing a Pub/Sub-triggered Cloud Function?**
> The message body arrives base64-encoded inside the CloudEvent's
> `message.data` field — Pub/Sub message bodies are opaque bytes on the
> wire, and Cloud Functions hands them to your function exactly as
> received, still encoded. If you don't decode it first, you'll either
> crash trying to `json.loads` a base64 string or silently process garbage
> depending on your error handling. I modeled that encode/decode step for
> real in `cloud_function_emulator.py` and wrote a dedicated round-trip
> test for it rather than skipping it as an implementation detail.

**Q3: How does Pub/Sub's dead-letter mechanism differ from SQS's, and why
does that matter for how you design a subscriber?**
> SQS tracks a receive count on the queue and redrives based on
> `maxReceiveCount` once a message's visibility timeout repeatedly
> expires. Pub/Sub tracks `deliveryAttempt` per subscription and lets you
> explicitly `nack()` a message to force immediate redelivery, rather than
> only being able to wait out the ack deadline. That means a Pub/Sub
> subscriber has a faster, more explicit failure signal available to it —
> which is exactly what I used in `pubsub_event_trigger.py`: a handler
> exception triggers an immediate `nack`, not a long wait, so a genuinely
> broken consumer gets its message dead-lettered faster, with less wasted
> redelivery latency, than an SQS-only design would.

**Q4: You said Pub/Sub's dead-letter target is "just a regular topic." Why
does that matter in practice?**
> It means the dead-letter path isn't a special, limited construct — you
> can attach a normal subscription to the dead-letter topic and process
> failed messages with the exact same tools (pull, ack, even build another
> downstream pipeline off it) as any other topic. I modeled that
> faithfully: `DeadLetterPolicy.dead_letter_topic` is a plain `Topic`
> instance, and my test for it creates an ordinary subscription on the DLQ
> topic and pulls the dead-lettered message out of it the normal way —
> there's no separate "DLQ API."

**Q5: What would you change before trusting this in a real production
deployment, versus what you built here for learning purposes?**
> The biggest simplification is that `handle_turn()` drains both
> subscriptions synchronously, in the same call that answers the
> conversation turn — that's deliberate for testability, but in a real
> deployment I'd let each subscription's Cloud Function trigger
> asynchronously and independently, exactly as GCP's own infrastructure
> does, so a slow analytics consumer genuinely can never add latency to
> the user-facing reply. I'd also want real ack-deadline extension
> (`modifyAckDeadline`) for a handler that's slow but still working, which
> I didn't model here since nothing in this milestone's workload needed
> it — I'd add it before trusting this for a handler with meaningfully
> variable processing time.

**Q6: Why reuse Milestone 41's JSON event-payload functions unchanged
instead of writing GCP-specific ones?**
> The event *payload* — "turn N in session S used tool T and did/didn't
> resolve a reference" — has nothing to do with which cloud is carrying
> it; that's a property of a well-designed event contract. Keeping it
> identical across both milestones, and only changing the transport
> envelope (plain string vs. base64 CloudEvent), proves the separation is
> real rather than asserted — and it means a team that later needed to
> migrate this pipeline from SQS to Pub/Sub (or supported both at once)
> would only have to touch the transport layer, not every consumer's
> parsing logic.

## Blockers requiring the human owner's action

None. `google-cloud-pubsub`/`functions-framework` remain uninstallable
offline, and the real GCP Pub/Sub emulator (a Java jar bundled with
`gcloud`) isn't fetchable here either — both re-confirmed this session,
same constraint as every prior AWS/GCP milestone, worked around the same
way (a real, tested, from-scratch emulator) rather than blocking on it.
