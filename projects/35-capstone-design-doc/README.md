# Milestone 46 — Phase 4 Capstone Design Doc

## What this is, in plain language

This is the one milestone in the whole 60-milestone program that is
**deliberately documentation-only, by design** (`ROADMAP.md` Milestone 46:
"written before coding starts"). Every other milestone's quality bar is "a
working, tested, runnable thing" — this one's job is to make sure the next
ten milestones (47–56, the actual capstone build) aren't improvised
session-by-session, the way a real engineer would write a design doc and
get it reviewed *before* opening an editor on a system that touches three
existing subsystems at once.

The capstone combines three things that already exist and are already
independently tested, real, and working:

- **Phase 1** — a trained classical ML model (breast-cancer diagnosis)
  served behind a hardened Flask API with rate limiting, structured
  logging, and input validation (`projects/01-classical-ml-pipeline/`).
- **Phase 2** — a real RAG (retrieval-augmented generation) pipeline:
  document ingestion/chunking, a persistent vector index, a context-
  grounded answer generator, guardrails, caching, and an API
  (`projects/09-rag-pipeline/` through `projects/19-phase2-rag-capstone/`).
- **Phase 3** — a secured, registry-driven LangGraph-shaped agent that can
  plan multi-step tasks, call tools (including the RAG pipeline and a
  calculator), recover from tool failures, remember conversation context,
  and defend against prompt injection
  (`projects/20-tool-using-agent-basics/` through
  `projects/34-phase3-langgraph-capstone/`).

This doc decides **what the combined system actually is** (not "glue all
three together" — a specific, coherent product shape, with a name and a
real reason someone would want it), **how the three layers compose**
(who calls whom, what's shared vs. duplicated), and **how Milestones
47–56 split the build into reviewable, independently-testable stages** —
so each of those sessions has a concrete spec to build against instead of
re-deciding architecture from scratch every day.

## The product: "Clinical Research Assistant" — an agentic RAG system with a real ML tool

**The concrete thing being built:** an agent-fronted service for a
(fictional, portfolio-scoped) clinical research team that needs to (a)
answer questions grounded in a corpus of research documents, (b) run a
real diagnostic classification on patient feature data when asked, and
(c) do both through one conversational interface that remembers context
across turns, with every answer auditable (source-cited, logged, and
security-scanned).

This framing was chosen over a generic "wire the three things together"
demo for three concrete reasons:

1. **It gives the classical ML model (Phase 1) a genuine reason to be an
   *agent tool*, not just a parallel HTTP endpoint nobody calls.** Project
   01's breast-cancer classifier and Project 09–19's document corpus are
   from unrelated domains today. A clinical-research framing makes "ask a
   question about a research document" and "classify this patient's
   tumor features" two tools *of the same assistant*, which is exactly
   the kind of heterogeneous tool-routing real agentic systems need to get
   right (and exactly what Milestone 32's multi-tool agent already proved
   it can do with a calculator + RAG tool — this extends that same
   mechanism to a real trained model).
2. **It matches what the Milestone 55 cost-awareness pass and Milestone
   56 security-review pass need to say something true about.** A
   healthcare-adjacent framing (even fictional/portfolio-scoped) forces
   honest answers to real interview-relevant questions: what would PII
   handling look like, what would a real deployment's compliance posture
   need, what's the honest gap between "this demo" and "this in
   production." Milestone 56 will document that gap explicitly rather
   than paper over it.
3. **It's truthful about scope.** This is not a claim that the existing
   breast-cancer classifier or document corpus are clinically validated
   or production-grade — they are the same free, local, portfolio-scoped
   artifacts Milestones 1–45 already built and tested. The "Clinical
   Research Assistant" name describes the *shape* of the integration
   (ML-tool + RAG-tool + agent, used in a plausible real scenario), not a
   claim of medical fitness. `README.md`/`RETROSPECTIVE.md` (Milestone 60)
   will restate this plainly for anyone reading the portfolio.

## Architecture

```mermaid
flowchart TB
    subgraph Client["Client (curl / browser / recruiter demo script)"]
        REQ["HTTP request: POST /session, POST /message"]
    end

    subgraph Capstone["projects/36-capstone-service/ (Milestones 47-56)"]
        API["capstone_api.py\nFlask app\n(Milestone 40/34 session + rate-limit\n+ logging shape, reused unchanged)"]
        GATE["security_gate node\n(Milestone 43 injection scanner,\nreused unchanged)"]
        GRAPH["capstone_graph.py\nLangGraph-shape:\nsecurity_gate -> route -> act -> audit_output"]
        PLAN["RegistryPlanningAgent\n(Milestone 36 + 39, reused unchanged)"]
        MEM["ConversationalAgent memory\n(Milestone 37, reused unchanged)"]
        TRACE["Tracer\n(Milestone 38, reused unchanged)"]

        subgraph Tools["Tool layer (Milestone 32's multi-tool pattern)"]
            RAGTOOL["RAG tool\n(wraps RagPipeline,\nMilestone 9/17/18/19/39,\nvia SecurityGuardedTool,\nMilestone 43)"]
            MLTOOL["NEW: Diagnosis tool\n(wraps Project 01's\nservice/app.py /predict\nvia SecurityGuardedTool)"]
            CALC["Calculator tool\n(Milestone 32, reused)"]
        end
    end

    subgraph RAGStack["Phase 2 stack (reused, not modified)"]
        CHUNK["Doc ingestion + chunking\n(Milestone 16)"]
        VEC["Vector index\n(Milestone 17)"]
        GEN["Answer generator\n(Milestone 18, registry-versioned\nvia Milestone 39)"]
        GUARD["RAG guardrails\n(Milestone 29)"]
    end

    subgraph MLStack["Phase 1 stack (reused, not modified)"]
        MODEL["Trained LogisticRegression\n/ RandomForest\n(Milestone 2, joblib artifact)"]
        VALID["Input validation + schemas\n(Milestone 3/12)"]
        MLLOG["Structured JSON logging\n(Milestone 14)"]
    end

    REQ --> API --> GATE --> GRAPH
    GRAPH --> PLAN --> MEM
    GRAPH --> TRACE
    PLAN --> RAGTOOL --> CHUNK
    RAGTOOL --> VEC --> GEN --> GUARD
    PLAN --> MLTOOL --> VALID --> MODEL --> MLLOG
    PLAN --> CALC
```

### How the three layers compose — the one decision this doc has to get right

The central design question is: **does the capstone call Phase 1/2's
services over HTTP (like a real microservice architecture), or does it
import their Python modules directly (in-process)?** This matters because
it changes what Milestones 47–56 actually build and what "integration
test" means for each.

**Decision: in-process module composition for the agent's tool layer,
with Phase 1 and Phase 2's own HTTP APIs kept running standalone and
addressable too.** Concretely:

- The new **diagnosis tool** imports `service/app.py`'s existing
  validation (`service/schemas.py`) and the trained model artifact
  directly (the same way Milestone 24's RAG tool reuses
  `RagPipeline.build_default()` in-process rather than making an HTTP
  call to Milestone 25's `/query` endpoint). This mirrors the *exact*
  precedent Milestone 45 already set with `RegistryDrivenRagTool` wrapping
  `RagPipeline` directly.
- Phase 1's Flask service (`service/app.py`) and Phase 2's RAG API
  (`projects/14-rag-api-service` / `19-phase2-rag-capstone`) **remain
  running, independently testable HTTP services** — Milestone 53's Docker
  Compose pass will run all of them side by side, because a real system
  this size would genuinely be deployed as separate services (different
  scaling needs: the ML model is CPU-bound and stateless per-request, the
  RAG pipeline holds a loaded vector index in memory, the agent holds
  per-session state).
- The capstone's own top-level HTTP API (`capstone_api.py`, new in
  Milestone 47) is the **only** one a client actually talks to end-to-end;
  it is the "front door." The other two services' APIs stay as
  independently-reachable debugging/ops surfaces (matching how Milestone
  40's agent API already coexists with Milestone 25's standalone RAG API
  today — nothing new here, just continued at the top level).

**Why not pure HTTP-to-HTTP composition for the tool calls themselves:**
every tool call in this program's agent stack (Milestones 24, 32, 34, 35,
36, 45) has been in-process so far specifically so that **error recovery
tests (Milestone 34) can inject real failures deterministically** without
needing a second live process. Switching the ML and RAG tools to live
HTTP calls at this stage would be new infrastructure risk (timeouts,
retries, port management across 3 services in the test suite) layered on
top of an already-large capstone scope, and it would **invalidate** the
timeout-injection and retry tests Milestone 34/44 already proved. In-
process composition keeps that proven reliability machinery working
unchanged, while Milestone 53's Compose pass still proves the services
*can* run and talk to each other over real sockets when deployed — the
honest way to get both guarantees without redoing tested work.

### New components this introduces (not reused from Phases 1-3)

| New component | Milestone | Why it's new, not reused |
|---|---|---|
| `diagnosis_tool.py` (`DiagnosisTool`, a `SecurityGuardedTool`-wrapped adapter around Project 01's model + validation) | 48/50 | No prior milestone ever made the classical ML model an *agent tool* — Milestone 1-15 only ever served it over raw HTTP. |
| `route` node (keyword/intent-based dispatch to RAG tool vs. diagnosis tool vs. calculator vs. plain conversation) | 47 | Milestone 32's multi-tool agent already does 2-tool routing (calculator + RAG); this extends the same `plan()`-style priority logic to 3 heterogeneous tools, one of which (diagnosis) needs *structured numeric* input, not free text — a genuinely new input-shape problem. |
| `capstone_api.py` top-level schemas for the diagnosis-tool's structured request shape | 47 | Milestone 40's `capstone_api_schemas.py` only validates free-text chat messages; a `/message` call that should trigger a diagnosis needs the 30 raw feature values validated *before* the tool runs, reusing Project 01's `service/schemas.py` validators rather than re-deriving them. |
| Docker Compose packaging (`docker-compose.yml`, or a documented emulation if no Docker binary is available — see Milestone 53) | 53 | No prior milestone packaged more than one service together; Milestones 1-45 each ran as a single local process under `pytest`. |
| `CAPSTONE_COST_ANALYSIS.md` | 55 | Analysis-only; explicitly labeled as "what this would cost for real," never an actual paid deployment (per the program's standing no-money rule). |

## Milestones 47–56: the build plan (what each session actually does)

This is the concrete session-by-session spec the design doc exists to
produce — each bullet is scoped to be realistically completable, tested,
and documented in one session (continuing the existing ~1 milestone/
session pace), building in dependency order:

47. **Core service skeleton + integration-test scaffolding.**
    `projects/36-capstone-service/` created; `capstone_graph.py`'s
    `security_gate -> route -> act -> audit_output` graph stubbed with a
    no-op `act` node; `conftest.py` fixtures for spinning up the graph in
    tests. No real tool wiring yet — this milestone's tests prove the
    skeleton's control flow (security gate blocks/passes correctly,
    routing picks the right branch for 3 synthetic intents) before any
    real tool is plugged in, the same "prove the frame before the
    content" order Milestone 33 used for the original LangGraph shim.
48. **Wire in the RAG pipeline** as the `route="research_question"`
    branch's tool, reusing `RegistryDrivenRagTool` from Milestone 45
    byte-for-byte. Integration test: a real research-corpus question
    produces a cited, guardrail-passed answer through the *new* top-level
    graph, not just the Milestone 45 graph directly.
49. **Wire in the agent/planning layer** — `RegistryPlanningAgent` +
    `ConversationalAgent` memory + `Tracer`, all reused unchanged from
    Milestone 45, now sitting *inside* the new `act` node so multi-step
    requests ("summarize document X, then tell me if a tumor with these
    features is likely malignant") get decomposed and routed per sub-task.
50. **Wire in the classical ML service** — the new `DiagnosisTool`
    (table above), with structured-input validation reusing
    `service/schemas.py`, tested against both a real malignant-leaning
    and real benign-leaning feature vector from Project 01's actual test
    set (not synthetic numbers) to get a real predicted label instead of
    a mocked one.
51. **Capstone end-to-end test suite** across all three integrated
    components — the mixed multi-step example above, run for real,
    asserting on both tool calls' real results and `tracer.events`
    showing the correct node sequence (mirrors how Milestone 45 proved
    its own node sequence for blocked vs. normal turns).
52. **MLOps pass**: versioning/structured logging/run metadata across the
    whole capstone, extending Milestone 5's (S3 artifact versioning) and
    Milestone 39's (registry) patterns to cover which model version +
    which registry-resolved RAG/decomposer version answered a given
    request, logged per-request the way Milestone 14 already logs
    Project 01's requests.
53. **Deployment packaging**: Docker Compose (or a documented, honestly-
    labeled emulation if no `docker`/`podman` binary turns out to be
    available in that session's environment — following the same
    "document the substitution transparently" precedent Milestone 3 set
    for Flask-instead-of-FastAPI) to run all three services with one
    command; a smoke test that starts the stack and exercises one request
    through it.
54. **AWS/GCP integration pass**: reuse whichever of Milestones 10/11 (S3/
    GCS artifact storage), 26 (SQS-style ingestion queue), 27 (Cloud
    Run-style deploy), 41/42 (event-driven triggers) make sense for this
    specific architecture — decided in that session based on what the
    capstone actually needs, not retrofitted for its own sake.
55. **Performance & cost-awareness pass**: realistic latency numbers
    (reusing Milestone 44's load-test harness against the new top-level
    API) plus a written, explicitly-labeled-as-analysis cost estimate for
    what a real paid deployment (managed Postgres-backed vector DB, a
    real hosted LLM API, autoscaled compute) would cost — no money spent,
    no account created.
56. **Security review pass**: an honest checklist of what's hardened
    (prompt-injection defense at 2+ layers, input validation on both
    tools, rate limiting) vs. explicitly out of scope for a portfolio
    project (no real auth/authz, no real PII handling, no encryption at
    rest) — framed as a learning-portfolio honesty document, not a
    production-readiness claim.

Milestones 57–60 (portfolio docs, interview-prep consolidation, final
test sweep, retrospective) are repo-wide passes that happen *after* the
capstone itself is built and are intentionally left for their own
sessions rather than pre-decided here.

## Decisions and trade-offs (explicit, so Milestones 47-56 don't re-litigate them)

- **Reuse over rebuild, everywhere possible.** Every existing, tested
  module (RAG pipeline, agent graph, security scanner, registry, tracer,
  session store) is imported and composed, never copy-pasted or rewritten
  "to fit better." This is the same discipline Milestone 45 already
  proved works at this scale (15 Phase-3 milestones composed with zero
  modification to any of their modules).
- **New code only where a real gap exists**: the diagnosis tool and the
  3-way router are the only genuinely new integration surfaces: Phase 1's
  model never had an agent-tool wrapper before, and no prior milestone
  routed across a numeric-input tool and two text-input tools at once.
- **In-process tool composition, standalone services for deployment** (see
  above) — chosen specifically to preserve Milestone 34/44's already-
  proven deterministic failure-injection and load-test guarantees.
- **No new free-tier account signups.** Everything in Milestones 47-56
  uses services already emulated/tested in Phases 1-3 (LocalStack-style S3/
  SQS, GCS/Cloud-Run emulators) — this design doc does not introduce a
  new cloud dependency; Milestone 54 picks *from* the existing emulated
  set.
- **Naming**: the new top-level project is `projects/36-capstone-service/`
  (continuing the existing sequential numbering; this design doc itself is
  `35-capstone-design-doc/`, keeping the "every milestone gets its own
  numbered project folder" convention intact even though Milestone 46 has
  no code).

## What could go wrong (risks flagged now, not discovered mid-build)

- **Routing ambiguity**: a message that could plausibly be either a RAG
  question or a diagnosis request (e.g. "what does a high mean radius
  mean for a tumor?" — informational, not a classification request) needs
  a test proving the router doesn't misfire into the ML tool for a
  text-only question. Milestone 47's routing tests will include this
  exact adversarial-but-realistic case, not just clearly-separated
  examples.
- **The diagnosis tool's structured-input shape doesn't fit a chat
  message naturally** — 30 raw numeric features can't reasonably be typed
  inline in free text. Milestone 50's design will accept either a
  structured JSON payload alongside the chat message (for a real client)
  or a short, explicitly-documented demo convention (reusing one of
  Project 01's real test-set rows by ID) for the test suite and README
  demo script — decided for real in that session, flagged here so it
  isn't missed.
- **Docker availability is unknown until Milestone 53's session actually
  checks** — following this program's standing honesty rule, that session
  will state plainly whether a real `docker compose up` was run and
  captured, or whether (like Milestone 3's Flask substitution) the
  packaging had to be documented/emulated instead.

## Interview prep

**Q: Why did you choose in-process composition for the agent's tools
instead of having the agent call each service over HTTP, the way a
microservices architecture normally would?**
A: I wanted to keep the deterministic failure-injection and load tests I'd
already built for the agent's error-recovery and tool-retry logic working
unchanged — those tests inject a fake timeout or a fake exception directly
into a tool call, which is reliable in-process and gets a lot flakier over
real sockets with real timeouts. So I kept tool calls in-process (same
pattern my RAG tool already used) but still packaged and deployed the
classical-ML service and the RAG service as separate, independently
runnable processes in Compose, since in a real deployment they'd have
genuinely different scaling needs — the ML model is stateless and CPU-
bound per request, the RAG pipeline holds a loaded vector index in memory.
That gave me both guarantees instead of picking one.

**Q: How does your router decide whether a user's message should go to
the RAG tool, the ML classification tool, or just be answered
conversationally?**
A: It extends the same priority-ordered keyword/intent check my earlier
multi-tool agent milestone already used for calculator-vs-RAG routing, but
now across three branches instead of two. The tricky case I specifically
tested for is a message that's *about* the ML tool's domain but isn't
actually asking for a classification — like asking what a feature means
versus asking to classify a specific patient's numbers. I wrote that
adversarial case as an explicit test before building the real capstone
router, specifically so routing ambiguity wasn't discovered after the
fact.

**Q: Why build a design doc milestone at all instead of just starting to
code the capstone?**
A: Because this capstone touches three previously-independent subsystems
at once, and I wanted the integration order, the reuse-vs-new-code
boundary, and the risk list decided once, deliberately, rather than
re-litigated session by session across ten more milestones. In a real job
that's the same reason you'd want a design doc reviewed before a multi-
team integration project starts — it's cheaper to catch "wait, how do
these three things actually talk to each other" on paper than three
sessions into the build.

**Q: What's the honest scope boundary here — what does "Clinical Research
Assistant" not actually do?**
A: It's not a claim of clinical validity — the underlying classifier is
the same portfolio-scoped breast-cancer dataset model from Phase 1, not a
validated diagnostic tool, and the document corpus is a small test corpus,
not a real research library. The framing exists to give the ML model and
the RAG pipeline a coherent reason to be tools *of the same agent*, which
is the actual integration skill the capstone is meant to demonstrate. I
say this explicitly in the design doc and will restate it in the final
retrospective so nobody reading the portfolio mistakes the demo's domain
for a real clinical claim.

**Q: How did you decide what was genuinely new work versus what you could
reuse unchanged?**
A: I went layer by layer through the existing Phase 1-3 modules and
checked whether an existing, already-tested adapter pattern already
covered the new case. The RAG tool wiring is a direct reuse of a Milestone
45 class, byte for byte. The only two things with no existing precedent
were a tool wrapper around the classical ML model (nothing before this
ever turned that model into an agent tool) and a 3-way router (the
existing router only ever chose between two tools). Flagging that
distinction up front is what let me scope Milestones 48/49 as "wire in,
test the integration" versus Milestone 50 as "build something new, then
test it."

## Hands-on assignment for you (beginner-friendly, ~15-20 min)

1. Read the Mermaid diagram above (or view it rendered on GitHub) and
   trace, by hand, what happens when a user's message is a prompt-
   injection attempt — which node catches it, and which nodes never run
   as a result. (Compare your answer against how Milestone 45's
   `security_gate` already behaves — this design doc reuses that node
   unchanged.)
2. Look at the "New components this introduces" table. For the
   `DiagnosisTool` row, write one sentence on why wrapping Project 01's
   *existing, trained* model as a tool is safer/faster than training a
   new model specifically for this capstone.
3. Pick one risk from "What could go wrong" and write what *you* would
   test first to catch it, before reading Milestone 47/50's actual build
   session — then compare your answer once that session's PROGRESS.md
   entry is written.

Report back in chat what you found for #1 and #2 — that's what gets
logged in `LEARNING_VERIFICATION.md` as actually verified by you.
