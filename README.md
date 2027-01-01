# AI/ML Engineering Portfolio

A 60-milestone, hands-on AI/ML engineering program built as 36 real, tested projects —
from a classical ML pipeline through RAG, vector databases, LangGraph agents, to a
combined "Clinical Research Assistant" capstone with MLOps, cloud integration, cost
analysis, and a security review. Every project has its own tests (1,527 passing
repo-wide, see **Local CI-style check** below), its own README with a beginner-friendly
explanation, an architecture diagram, and an "Interview prep" Q&A section.

A scheduled Claude task runs twice a day, picks up exactly where the previous session
left off (via this repo's git history), builds and tests one real piece of work, and
commits + pushes it here. **Milestones completed: 56 / 60** — see `PROGRESS.md` for the
full session-by-session log.

## Where to start

- **New here?** Read this file, then skim `ROADMAP.md` for the full 60-milestone plan.
- **Want the story of how it was built, session by session, with real test output?**
  Read `PROGRESS.md`.
- **Studying for an interview off this portfolio?** Every project README below has its
  own "Interview prep" section with realistic questions and model answers.
- **Want to run something yourself?** Each project folder has its own README with setup
  and test instructions. The fastest way to confirm everything works is
  `./scripts/check.sh` (see bottom of this file).

## How this repo is organized

- `ROADMAP.md` — the full 60-milestone plan, phase by phase, each item marked `[x]`
  (done, with a one-paragraph summary of what was actually built) or `[ ]` (not started).
- `PROGRESS.md` — a dated log, one entry per session (AM/PM): what was built, real test
  output, git commit hash, and any blockers that needed the human owner's action.
- `LEARNING_VERIFICATION.md` — tracks which concepts/skills have actually been
  hands-on verified by the human owner (not just built by Claude).
- `REFERENCES.md` — links and notes worth keeping (papers, docs, tutorials) gathered
  while building each milestone.
- `projects/` — one subfolder per project (01 through 36 below), each with its own code,
  tests, and README (what it is, how to run it, design decisions, interview prep).
- `scripts/` — repo-wide tooling that isn't scoped to one project: `check.sh` / `ci_check.py`
  (lint + test + secret-scan every project in one command, Milestone 13) and
  `secret_scan.py`.
- `pyproject.toml` — repo-wide `ruff` lint configuration, shared by every project.

## Phase 1 — Foundations (Milestones 1–15)

Classical ML, served behind a hardened API, plus the AWS/GCP storage basics every later
phase reuses.

- [`01-classical-ml-pipeline`](projects/01-classical-ml-pipeline/) — a trained classical-ML
  model (breast-cancer classification, scikit-learn) served behind a Flask API with rate
  limiting, body-size limits, structured logging, experiment tracking, and hyperparameter
  search — the Phase 1 flagship that Phases 2–4 reuse as a real component, not a toy.
- [`02-embeddings-semantic-search`](projects/02-embeddings-semantic-search/) — local
  sentence embeddings (TF-IDF + SVD, no API key) with tested similarity properties.
- [`03-semantic-search-engine`](projects/03-semantic-search-engine/) — a from-scratch
  vector index + semantic search engine built on Project 02's embeddings.
- [`04-aws-s3-storage-workflow`](projects/04-aws-s3-storage-workflow/) — an S3-shaped
  storage workflow (LocalStack-emulated) for Project 01's model artifacts.
- [`05-gcp-storage-workflow`](projects/05-gcp-storage-workflow/) — the GCS-shaped
  equivalent, with real generation-based versioning semantics.

## Phase 2 — Applied NLP, RAG & Vector Databases (Milestones 16–30)

A full retrieval-augmented-generation system, built piece by piece and hardened for
production.

- [`06-document-ingestion-chunking`](projects/06-document-ingestion-chunking/) — a real
  5-document corpus plus two chunking strategies (fixed-size, sentence-aware), tested for
  boundary correctness and metadata preservation.
- [`07-vector-db-chunks`](projects/07-vector-db-chunks/) — a persistent, Chroma-shaped
  vector database indexing Project 06's chunks, evaluated with a hand-labeled 16-query
  precision/recall/MRR benchmark.
- [`08-local-llm-generation`](projects/08-local-llm-generation/) — a from-scratch n-gram
  language model plus a context-grounded extractive answer generator behind a swappable
  `LLMClient` interface (the generative-vs-extractive trade-off documented honestly).
- [`09-rag-pipeline`](projects/09-rag-pipeline/) — wires retrieval (07) and generation (08)
  into one stateful, end-to-end-tested `RagPipeline`, served behind a Flask API.
- [`10-langchain-rag`](projects/10-langchain-rag/) — the same RAG pipeline rebuilt with
  LangChain-shaped LCEL abstractions, to compare the imperative vs. declarative styles.
- [`11-prompt-engineering-testing`](projects/11-prompt-engineering-testing/) — a test
  suite that checks LLM output against a structured JSON contract across four different
  prompt variants.
- [`12-multi-document-rag-attribution`](projects/12-multi-document-rag-attribution/) —
  multi-document RAG with real per-sentence source attribution surfaced in the API
  response, not just "retrieval spans multiple documents."
- [`13-caching-layer`](projects/13-caching-layer/) — a disk-backed (SQLite) cache for
  repeated queries and embeddings, proven with real call-counters, and that survives a
  process restart.
- [`14-rag-api-service`](projects/14-rag-api-service/) — both RAG pipelines (09 and 10)
  behind one hardened HTTP API: rate limiting, request-size limits, structured logging.
- [`15-aws-sqs-ingestion-queue`](projects/15-aws-sqs-ingestion-queue/) — an SQS-style
  async ingestion queue replacing the synchronous `for`-loop document ingestion.
- [`16-gcp-cloud-run-deploy`](projects/16-gcp-cloud-run-deploy/) — a Cloud Run-style
  deployment for the RAG API, with traffic splitting and autoscaling behavior tested.
- [`17-vector-db-deep-dive`](projects/17-vector-db-deep-dive/) — a head-to-head comparison
  of two vector stores (custom `VectorIndex` vs. a Chroma-like client) on indexing speed,
  recall, and memory, with real measured numbers.
- [`18-rag-guardrails`](projects/18-rag-guardrails/) — guardrails that make the RAG
  pipeline refuse to answer outside its indexed corpus, tested with in- and
  out-of-domain queries.
- [`19-phase2-rag-capstone`](projects/19-phase2-rag-capstone/) — the Phase 2 capstone: a
  single, polished, deployable service combining chunking, retrieval, generation,
  caching, async ingestion, and guardrails (Milestones 16–29) into one project.

## Phase 3 — AI Agents, LangGraph & Tooling (Milestones 31–45)

Tool-using agents built up from a single calculator tool to a secured, observable,
memory-aware, multi-tool LangGraph service.

- [`20-tool-using-agent-basics`](projects/20-tool-using-agent-basics/) — a single-tool
  (calculator) agent with tested function-calling/parsing — the first Phase 3 project.
- [`21-multi-tool-agent`](projects/21-multi-tool-agent/) — extends to 2–3 tools
  (calculator + the Phase 2 RAG API) with tested tool-selection logic.
- [`22-langgraph-agent`](projects/22-langgraph-agent/) — the Project 21 agent rebuilt as
  an explicit LangGraph-style graph (plan → pick tool → run tool → reply).
- [`23-agent-error-recovery`](projects/23-agent-error-recovery/) — injects real tool
  failures (timeouts, bad output) and verifies retry-then-fallback behavior.
- [`24-agent-rag-integration`](projects/24-agent-rag-integration/) — end-to-end tests
  proving the agent-plus-RAG integration genuinely works together, not just in isolation.
- [`25-planning-agent`](projects/25-planning-agent/) — task decomposition for multi-step
  prompts, tested on real "do X then Y" requests a single-tool-per-turn agent can't handle.
- [`26-agent-memory`](projects/26-agent-memory/) — short-term conversational memory,
  tested for correct carry-over across turns and correct reset between sessions.
- [`27-agent-observability`](projects/27-agent-observability/) — structured step-by-step
  tracing of what the agent did and why, so a wrong tool call is debuggable after the
  fact.
- [`28-model-prompt-registry`](projects/28-model-prompt-registry/) — an MLOps-style
  version registry for the agents' models/prompts, so "what config produced this
  answer" is always answerable.
- [`29-agent-api-service`](projects/29-agent-api-service/) — a session-based, hardened
  Flask API in front of the agent (the first time it's callable over HTTP, not just as
  a Python object).
- [`30-agent-event-pipeline`](projects/30-agent-event-pipeline/) — an AWS Lambda-style
  event-driven pipeline: every agent turn publishes a real event for async processing.
- [`31-agent-gcp-event-pipeline`](projects/31-agent-gcp-event-pipeline/) — the GCP
  equivalent (Pub/Sub + Cloud Functions, emulated).
- [`32-agent-prompt-injection-defense`](projects/32-agent-prompt-injection-defense/) —
  input sanitization against prompt injection in tool inputs, tested adversarially.
- [`33-agent-api-load-test`](projects/33-agent-api-load-test/) — a real load/stress test
  of the agent API measuring actual latency and throughput under concurrency.
- [`34-phase3-langgraph-capstone`](projects/34-phase3-langgraph-capstone/) — the Phase 3
  capstone: every agent-stack piece above (multi-tool, retries, RAG, planning, memory,
  observability, registry, security) combined into one secured, registry-driven service.

## Phase 4 — Capstone, MLOps Polish & Portfolio (Milestones 46–56, in progress through 60)

A single larger agentic-RAG product, "Clinical Research Assistant," combining Phases
1–3 into one real system, plus the MLOps, cloud, cost, and security passes a real team
would expect before calling it done.

- [`35-capstone-design-doc`](projects/35-capstone-design-doc/) — the architecture design
  doc written *before* any capstone code, with the key in-process-vs-HTTP
  tool-composition decision made and justified, and a session-by-session build plan.
- [`36-capstone-service`](projects/36-capstone-service/) — the capstone itself, built
  incrementally across Milestones 47–56: a `security_gate → route → act → audit_output`
  LangGraph routing between a reused RAG tool, a reused agent/planning layer, and a new
  tool wrapping Project 01's real trained classifier; an end-to-end test suite across all
  three integrated components; an MLOps pass (versioning, structured logging, run
  metadata); Docker Compose deployment packaging; real AWS/GCP integration (S3-backed
  model artifact storage, Pub/Sub event rollups); a performance & cost-awareness pass
  (real measured latency/throughput, honest analysis-only cloud cost estimate); and a
  security review (a 14-row checklist, every "hardened" row backed by a real passing
  test, with two genuine gaps — no authentication, no Docker `USER` directive —
  documented rather than hidden).

## What's left (Milestones 57–60)

- **57 — Full portfolio documentation pass** *(this file)*: top-level `README.md`
  rewritten as a portfolio front page linking every project with a one-line pitch each.
- **58 — Interview-prep consolidation**: every project's "Interview prep" section pulled
  into one `INTERVIEW_PREP.md` to study from end to end.
- **59 — Final test sweep**: re-run every project's test suite from a clean clone to
  confirm nothing has silently broken; fix anything that has.
- **60 — Program retrospective**: an honest `RETROSPECTIVE.md` — what's genuinely strong,
  what's intentionally scoped out (e.g. emulated rather than real billed cloud), and
  recommended next steps beyond the 60 milestones.

## Status

Restarted on 2026-12-04 with a clean, empty repository (no prior project files existed
anywhere recoverable — see `PROGRESS.md` for details). Every entry in `PROGRESS.md` from
that point reflects real, verified work: tests that were actually run, not assumed.
Accelerated on 2026-12-04 (evening) from one session/day to two sessions/day
(~7:13 AM / ~7:13 PM Central), targeting full completion in ~30 calendar days at the
*same* original depth and quality bar — see `PROGRESS.md`'s top note for details.

## Automation

A scheduled Claude task runs twice daily (≈7:13 AM and ≈7:13 PM America/Chicago),
unattended:
1. Clones/pulls this repo fresh.
2. Reads `PROGRESS.md` and `ROADMAP.md` to find the next unblocked milestone (never
   redoing or duplicating completed work).
3. Builds, tests, and documents it for real — no invented test output.
4. Commits and pushes the verified work back to this repo.
5. Sends a session report with commit links and actual test results.

See `PROGRESS.md` for the full daily log, including any blockers that need the human
owner's action (paid services, account changes, anything needing real credentials).

## Local CI-style check

Run `./scripts/check.sh` from the repo root to lint, test, and secret-scan every project
in one command (Milestone 13) — see `scripts/README.md` for details, or just run it:

```
$ ./scripts/check.sh
Running CI-style checks over 36 project(s)...
...
ci_check: all checks passed.
```

As of this README's last update, that's **36 projects, 1,527 tests, all passing**, lint
clean, secret scan clean.
