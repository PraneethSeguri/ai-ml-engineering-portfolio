# Milestone 27: GCP project #2 — Cloud Run-style deployment, traffic splitting, and autoscaling for the RAG API

## What this does and why (beginner-friendly)

Every earlier milestone in Phase 2 built *pieces* of a RAG system — chunking
(Milestone 16), a vector index (Milestone 17), an LLM-backed answer engine
(Milestone 18), a full pipeline (Milestone 19), and finally a hardened HTTP
API wrapping all of it (Milestone 25, `projects/14-rag-api-service`). But
none of those milestones answered a question every real ML team eventually
has to answer: **how does this thing actually run in production, serve
traffic, get upgraded without downtime, and get rolled back the moment a
new version turns out to be broken?**

That's what **Google Cloud Run** is for: a "serverless containers" platform
where you give it a container image and it handles running however many
copies of it are needed to serve current traffic, including scaling down to
*zero* running copies (and zero cost) when nobody's asking for it. This
project builds a real, tested, from-scratch emulator of the specific parts
of Cloud Run that matter for operating a real service, and uses it to
actually deploy Milestone 25's real RAG API — not a toy stand-in.

Concretely, this project demonstrates, with real passing tests and a real
runnable demo, the four things a working ML engineer is expected to know
about running a service like this in production:

1. **Immutable revisions.** Every deploy creates a brand-new, versioned
   revision; nothing is ever edited in place. This is what makes rollback
   possible — the old, working version never goes away just because a new
   one was deployed.
2. **Traffic splitting (canary releases).** A new revision doesn't have to
   take 100% of traffic immediately. You can send it 20%, watch it behave
   correctly against real production-shaped requests, and only then promote
   it — or, if it's broken, roll back having only ever exposed 20% of users
   to the problem.
3. **Concurrency-based autoscaling, including scale-to-zero.** Instances
   (running copies of the container) are created on demand as concurrent
   request volume exceeds what existing instances can absorb, and removed
   again after they've been idle — all the way down to zero if the
   service's `min_instances` is 0, which is the entire reason "serverless"
   billing *can* be cheaper than an always-on VM. (Real nuance, verified
   against Google's docs rather than assumed: whether zero running
   instances actually means zero cost depends on Cloud Run's billing mode
   — the default request-based billing charges nothing while idle, but
   instance-based billing charges for an instance's full lifecycle even
   when it isn't serving a request. This emulator models the
   instance-count mechanics that are the same under either billing mode,
   not GCP's billing rules themselves — see `REFERENCES.md` for the
   source.)
4. **Cold starts are a real, measurable cost.** The first request to a
   brand-new instance pays a startup delay; later requests to the same
   warm instance don't. This project's emulator models that explicitly so
   you can see — not just read about — the latency tradeoff `min_instances`
   buys you.

## Toolchain substitution — documented honestly, same discipline as every prior milestone

The roadmap asks for "GCP's free tier or a local emulator, whichever is
genuinely free with no billing enabled." Here's exactly what was checked,
in this exact order, before building a substitute — matching every prior
milestone's (Milestone 10, Milestone 11, Milestone 26) same discipline:

```
$ gcloud --version
Google Cloud SDK 570.0.0   # the CLI itself IS installed...

$ gcloud auth list
No credentialed accounts.
To login, run:
  $ gcloud auth login `ACCOUNT`
# ...but there is no authenticated account, and `gcloud auth login` needs
# an interactive browser flow this unattended, headless scheduled session
# cannot perform. Logging into a real Google Cloud account on this
# account's behalf is also explicitly out of scope per this program's
# standing rules (no real cloud account provisioning without the human
# owner's direct action).

$ python3 -c "import google.cloud.run"
ModuleNotFoundError: No module named 'google.cloud'
# the real google-cloud-run Python client isn't installed either, and this
# account's network access doesn't reach PyPI to install it (same
# unchanged root cause as every prior milestone's substitution).

$ docker ps
failed to connect to the docker API at unix:///var/run/docker.sock:
dial unix /var/run/docker.sock: connect: no such file or directory
# the docker CLI is installed, but there is no docker daemon running in
# this environment, so even a purely-local "build and run a real
# container" approach (sidestepping GCP auth entirely) isn't available.
```

Three independent paths to the real thing were checked and all three were
genuinely unavailable in this environment (not skipped for convenience).
So, same as Milestones 10/11/26: a real, from-scratch emulator of the
relevant Cloud Run semantics was built instead, in
`src/cloud_run_service.py`. It is **not** a renamed copy of Milestone 11's
GCS emulator or Milestone 26's SQS emulator — revisions, traffic splits,
instances, concurrency, and cold starts are a genuinely different
operational model from object storage or queueing, and the emulator models
each of those concepts for real (see the module's docstring for exact
definitions). Where this emulator *does* run a real artifact end to end: it
deploys and serves Milestone 25's actual Flask app (`create_app` from
`projects/14-rag-api-service/src/app.py`), unmodified, including its real
`/health` and `/query` routes and its two real RAG engines — this project
adds a deployment/scaling layer in front of a real service, it does not
fake the service itself.

If a real GCP account becomes available later, the only code that would
need to change is `src/cloud_run_client.py` (swap its method bodies for
real `gcloud run` CLI calls or the real `google-cloud-run` Python client)
— nothing about how `app.py`, `scripts/run_deploy_demo.py`, or the test
suite call it would need to change, because the client's method names and
keyword arguments already mirror real `gcloud run` command flags
(`concurrency`, `min_instances`, `max_instances`, `--to-revisions`).

## Architecture

```mermaid
flowchart TB
    subgraph Client["Caller (demo script / tests)"]
        Req["HTTP-shaped request\n(GET /health, POST /query)"]
    end

    subgraph Emulator["cloud_run_client.py + cloud_run_service.py (this milestone)"]
        Client2["CloudRunClient\n(gcloud run-shaped methods)"]
        Svc["CloudRunService\n'rag-api'"]
        Traffic["Traffic split\n{v1: 80%, v2: 20%}"]
        R1["Revision v1\n(ready)"]
        R2["Revision v2\n(ready, canary)"]
        I1a["Instance 1"]
        I1b["Instance 2\n(spawned under load)"]
        I2a["Instance 1"]
        Reconcile["Idle reconciliation\n(scale down, respects\nmin_instances floor)"]
    end

    subgraph Real["Milestone 25: real RAG API (unmodified)"]
        App["create_app()\nFlask app"]
        Imp["Imperative RagPipeline\n(Milestone 19)"]
        Lcel["LangChain LCEL app\n(Milestone 21)"]
        Index["Milestone 17 vector index\nover Milestone 16 chunks"]
    end

    Req --> Client2
    Client2 -->|deploy / update_traffic / rollback| Svc
    Svc --> Traffic
    Traffic -->|weighted pick| R1
    Traffic -->|weighted pick| R2
    R1 --> I1a
    R1 --> I1b
    R2 --> I2a
    I1a -. "each instance calls\napp_factory() independently" .-> App
    I1b -.-> App
    I2a -.-> App
    App --> Imp
    App --> Lcel
    Imp --> Index
    Lcel --> Index
    Svc -.->|after every request| Reconcile
    Reconcile -.->|removes idle instances| R1
    Reconcile -.->|removes idle instances| R2
```

## Implementation guide

### Layout

```
projects/16-gcp-cloud-run-deploy/
├── src/
│   ├── cloud_run_service.py   # core emulator: revisions, traffic, instances, autoscaling
│   ├── cloud_run_client.py    # gcloud-run-shaped thin wrapper over the service
│   └── rag_service_access.py  # cross-project import wiring to Milestone 25's create_app
├── scripts/
│   └── run_deploy_demo.py     # real, runnable end-to-end demo (see reports/demo_run_output.txt)
├── reports/
│   └── demo_run_output.txt    # real captured output from an actual run of the demo
└── tests/
    ├── fake_apps.py                      # fast, deterministic Flask apps for unit tests
    ├── test_cloud_run_service.py         # 18 tests against the core emulator
    ├── test_cloud_run_client.py          # 6 tests against the gcloud-shaped client
    └── test_real_rag_service_deploy.py   # 2 tests deploying the REAL Milestone 25 app
```

### How to run it

```bash
cd projects/16-gcp-cloud-run-deploy

# Run the test suite (26 tests, ~2 seconds, including 2 that deploy the
# real Milestone 25 RAG API end to end):
python3 -m pytest tests/ -v

# Run the full narrated demo (deploys the real RAG API, canary-releases a
# second revision, promotes it, rejects a deliberately broken third
# revision, rolls back, and demonstrates both a min_instances floor and a
# real scale-to-zero + cold-start-again cycle). Takes ~8 seconds (includes
# two real ~2s sleeps to cross idle timeouts for real, not mocked):
python3 scripts/run_deploy_demo.py
```

### Key design decisions and trade-offs

- **Real sleeps vs. injectable clock, deliberately split by use case.**
  Idle-timeout/scale-down logic takes an injectable `clock` callable
  (`FakeClock` in the tests), so unit tests can simulate "35 seconds passed"
  instantly and deterministically rather than actually sleeping 35 real
  seconds in CI. Cold-start *delay*, by contrast, uses an injectable
  `sleep` callable that tests replace with a no-op — the point there isn't
  to wait, it's to assert that a delay *was requested* (`RouteResult.cold_start
  == True`). The demo script, which is meant to be watched and understood by
  a human, uses the real clock and real short sleeps (0.3s cold starts, a
  few real multi-second idle waits) so the scale-to-zero behavior is
  actually visible happening in real time, not just asserted in a test.
- **Each instance is an independently-built container, not a shared app
  object.** `_spawn_instance_locked` calls `app_factory()` again for every
  new instance rather than reusing the first one. This is intentional and
  tested (`test_each_spawned_instance_is_an_independently_built_container`):
  real Cloud Run instances are separate OS processes with no shared memory,
  so any in-process state (an in-memory cache, a counter) is per-instance —
  a real production gotcha for anyone who assumes "the service" has one
  shared memory space. The cost is that pre-warming `min_instances=3`
  really does call the real app factory 3 extra times; for the real
  Milestone 25 app, that's a few real seconds of real engine-building work,
  same as a real container cold start would cost in real Cloud Run.
- **A failed readiness probe never touches existing traffic.** `deploy()`
  builds and probes the new revision's container *before* taking any
  action on the live traffic split; if the probe fails, it raises
  immediately and the existing split is provably untouched (see
  `test_failed_readiness_probe_raises_and_leaves_traffic_untouched`). This
  mirrors real Cloud Run's rollout safety behavior and is the reason a
  deploy can safely be done against a live, serving production traffic
  split without a maintenance window.
- **`max_instances` is a hard ceiling enforced by reuse, not a soft
  suggestion.** When at the ceiling, new requests are routed to the
  *least-loaded* existing instance rather than ever creating one more
  instance than configured — this models real Cloud Run's documented
  behavior that `max_instances` bounds cost/capacity and excess requests
  queue against existing instances (up to a request timeout) rather than
  scaling without bound.
- **Traffic-split routing uses a seeded `random.Random`, injectable for
  tests.** `test_routing_respects_traffic_split_over_many_requests` checks
  statistical convergence toward the configured split over 2,000 samples
  rather than asserting an exact count, because true weighted-random
  routing (the real Cloud Run behavior) is inherently probabilistic — the
  real demo run above landed at 84/16 against a configured 80/20 split,
  which is well within normal sampling variance.

## Interview prep

**Q1: Walk me through what happens, step by step, when you `gcloud run
deploy` a new version of a service that's currently serving 100% of
production traffic.**

> A new revision gets created — revisions are immutable, so this never
> touches the currently-live one. Cloud Run builds the new revision's
> container and runs a readiness check against it before it's eligible for
> any traffic at all; if that check fails, the deploy is rejected and the
> old revision keeps serving 100%, untouched. Only once the new revision is
> healthy do you actually move traffic to it, and that's a separate,
> explicit step from the deploy itself — you can deploy at 0% traffic,
> watch it, then shift traffic gradually. I built and tested exactly that
> sequencing in my Cloud Run emulator: `deploy()` probes before it ever
> calls `_assign_traffic_locked`, and a failed probe raises before touching
> the live split at all.

**Q2: What's the actual point of canary deployments — why not just deploy
straight to 100%?**

> Blast radius. If a new revision has a bug that only shows up under real
> production traffic patterns — not caught by any pre-deploy test — sending
> it 20% of traffic first means only 20% of requests are affected while you
> find out, instead of 100%. And because the old revision is still fully
> configured and ready (not deleted), getting back to "only the known-good
> version is live" is a traffic-routing change, not a redeploy — seconds,
> not minutes. In my demo, I deploy a canary at 20%, run 100 requests
> through the split and see it land at 84/16 against the configured 80/20
> (random sampling variance, which is expected and is why you check it
> statistically, not request-by-request), then separately simulate a third,
> genuinely broken revision — its readiness probe fails and the deploy is
> rejected outright, well before it ever got anywhere near production
> traffic.

**Q3: How does "scale to zero" actually work, and why would you want it?**

> Cloud Run tracks how long each instance has gone without serving a
> request. Once an instance has been idle past a configured timeout, it's
> removed — and if `min_instances` is 0, that can go all the way down to no
> running instances at all. Under Cloud Run's default request-based
> billing that means no compute cost while nothing's happening; under
> instance-based billing you'd still pay for an instance's lifecycle even
> while idle, so "scale to zero" is really about instance count, and
> whether it's also zero-cost depends on which billing mode you're on. The
> trade-off either way is the next request after that has to start a
> brand-new instance from nothing, which takes real time — a "cold start."
> `min_instances=1` (or higher) avoids that at the cost of always paying
> for at least one idle instance. I tested both paths explicitly: with
> `min_instances=1`, idle reconciliation stops removing instances once it
> hits that floor; with `min_instances=0`, it really does go to zero, and I
> confirmed the very next request after that pays a fresh cold start
> (`cold_start=True` again, and it's a genuinely new `instance_id`).

**Q4: How does concurrency-based autoscaling decide when to create a new
instance versus reuse an existing one?**

> Each revision has a `concurrency` setting — the max number of requests one
> instance will handle at the same time. When a request comes in, the
> router looks for an existing instance that's below that limit; if every
> existing instance is already at its concurrency limit and there's room
> under `max_instances`, it spins up a new one (paying a cold start). If
> you're already at `max_instances`, it doesn't create a 6th instance to
> serve a 6th concurrent request past a 5-instance ceiling — it queues onto
> the least-loaded existing instance instead, because `max_instances` is a
> hard cost/capacity ceiling, not a suggestion. I tested this with real
> concurrent threads hitting a `concurrency=1` service and confirming
> multiple distinct instances actually got created to serve them in
> parallel, and separately confirmed a `max_instances=2` ceiling is never
> exceeded even under 20 sequential requests that would otherwise justify
> more.

**Q5: You said you built an emulator instead of using real Cloud Run — how
do you know it actually reflects real behavior, and not just your own
assumptions about it?**

> Two things keep it honest. First, every behavior I claim is backed by a
> specific, named test — concurrency-driven scale-up, the `max_instances`
> ceiling, idle scale-down respecting the `min_instances` floor, atomic
> traffic splitting, and rollback — so "it works like Cloud Run" is a
> falsifiable claim with evidence, not a description. Second, and more
> importantly, the emulator doesn't just deploy a toy app I wrote to make
> the tests easy — two of my test files, and the full demo script, actually
> deploy and serve real traffic through Milestone 25's real RAG API,
> including its real two LLM-backed engines and real vector index. That's
> the thing I'd point to if someone doubted it: it's not simulating a fake
> service, it's adding a real deployment/scaling layer in front of a real
> one.

**Q6: If you had a real GCP account available, what would you actually
change to go from this emulator to the real thing?**

> Only `cloud_run_client.py`'s method bodies — the thin wrapper layer.
> Its method names and keyword arguments (`concurrency`, `min_instances`,
> `max_instances`, `update_traffic(..., to_revisions=...)`) were deliberately
> chosen to mirror real `gcloud run` flags and subcommands, so they'd
> become real `gcloud run deploy` / `gcloud run services update-traffic`
> calls (or the real `google-cloud-run` Python client) without changing
> their signatures. Nothing in the demo script or the test suite's calling
> code would need to change — they only talk to the client, never to the
> emulator's internals directly.

## Hands-on verification for you (beginner-friendly, ~15-20 min)

1. Run `python3 scripts/run_deploy_demo.py` from this project's directory
   and read the output top to bottom. Find the line showing the canary
   traffic split percentages after 100 requests — are they close to the
   configured 80/20? (They won't be exact — that's expected; explain in one
   sentence why.)
2. Open `reports/demo_run_output.txt` (a real saved run) and find where a
   deploy gets rejected. What HTTP status code did the broken revision's
   `/health` endpoint return, and why did that cause the deploy to fail
   before touching live traffic?
3. Open `src/cloud_run_service.py` and find `_reconcile_idle_instances_locked`.
   In your own words, explain why it checks `current_count <= keep_floor`
   inside the loop instead of just removing every instance that's been idle
   long enough.

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
