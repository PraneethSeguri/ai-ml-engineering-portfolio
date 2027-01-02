# AI/ML Engineering Roadmap — 60 Milestones, Accelerated to ~30 Days

**Schedule change (2026-12-04):** Originally one real session/day for 60 days. Now
**two real sessions per day** (≈7:13 AM and ≈7:13 PM Central), each completing one full
milestone to the *same* depth/quality bar as before — so the full 60-milestone scope is
unchanged, only the calendar time is compressed to roughly 30 days. If a milestone is too
deep for one session, it's fine to split it across AM+PM (or into the next day) rather
than ship a shallower version — see PROGRESS.md for the honest, session-by-session record
of what's actually done.

Constraints for every milestone:
- Free tools and services only (open-source libraries, free-tier APIs/cloud, local
  compute, or local emulators like LocalStack for AWS). No paid cloud resources, no paid
  API keys, no billing setup, ever — unless the human owner explicitly unblocks one in
  chat first.
- Every milestone ends in something runnable and tested, with real `pytest` (or
  equivalent) output recorded in PROGRESS.md — never a description of expected behavior.
- Every completed milestone's project README gets: a beginner-friendly explanation, a
  Mermaid architecture diagram, an implementation guide, and an interview-prep section
  (see PROGRESS.md / the scheduled task's standing instructions for the exact bar).
- Skill areas to weight heavily throughout, not just in isolated projects: **AWS, GCP,
  RAG, LLMs, LangChain, LangGraph, AI agents, vector databases, APIs, and MLOps.**

---

## Phase 1 — Foundations (Milestones 1–15, ~Days 1–8)
1. [x] Project environment, repo conventions, testing discipline. *(Done — Day 1 AM)*
2. [x] Classical ML end-to-end project: data → features → model → evaluation → tests.
   See `projects/01-classical-ml-pipeline/` (breast cancer classification,
   17/17 tests passing, logistic regression + random forest compared). *(Done — Day 1)*
3. [x] Model serving: wrap Milestone 2's model behind a local HTTP service with input
   validation, a `/predict` endpoint, and API-level tests. Built with **Flask** instead of
   FastAPI (FastAPI unavailable — no network access to install it in this environment;
   documented in the project README). See `projects/01-classical-ml-pipeline/service/`,
   10/10 new service tests passing (27/27 total for the project). *(Done — Day 1 PM)*
4. [x] Containerize Milestone 3 with Docker; document build/run; add a smoke test that
   runs the container and hits the endpoint. Docker daemon had to be started manually
   and a substitute base image built locally via `docker import` (no container registry
   reachable from this account); the `Dockerfile` itself defaults to the real public
   `python:3.13-slim` base. See `projects/01-classical-ml-pipeline/Dockerfile` and
   `scripts/docker_smoke_test.sh`. *(Done — Day 2 AM)*
5. [x] Experiment tracking & reproducibility: structured run metadata (params, metrics,
   git commit hash) for every training run. MLflow checked first and found not
   installed with no network access to install it (same substitution discipline as
   Milestones 3–4); built a local SQLite + JSONL run log instead
   (`src/experiment_tracking.py`), wired into `run_pipeline` so every real run is
   tracked automatically, with an MLflow-shaped API for an easy future swap-in.
   See `projects/01-classical-ml-pipeline/src/experiment_tracking.py` and
   `scripts/show_experiments.py`, 10/10 new tests passing (37/37 total for the
   project). *(Done — Day 2 PM)*
6. [x] Hyperparameter search (grid or random search + cross-validation) on Milestone 2's
   model; document the real before/after metric change. Built `src/hyperparameter_search.py`
   (`GridSearchCV` + `StratifiedKFold`, scaler wrapped inside an `sklearn.Pipeline` so CV
   folds never leak scaling stats) for both Logistic Regression and Random Forest, with
   a real before/after comparison script and 7/7 new tests passing (44/44 total for the
   project). See `projects/01-classical-ml-pipeline/src/hyperparameter_search.py` and
   `scripts/run_hyperparameter_search.py`. *(Done — Day 3 AM)*
7. [x] Data/feature validation layer (schema checks, range checks) with tests for both
   valid and intentionally invalid inputs. Built `src/data_validation.py`
   (`validate_raw_dataframe` for the 30 raw features + target labels,
   `validate_engineered_dataframe` for the derived ratio columns), wired into
   `run_pipeline` (on by default), reusing `service/schemas.py`'s
   `RAW_FEATURE_NAMES` as the single source of truth shared with the Milestone 3
   serving-time validator. 18/18 new tests passing (62/62 total for the
   project). See `projects/01-classical-ml-pipeline/src/data_validation.py`.
   *(Done — Day 3 PM)*
8. [x] Intro to embeddings: generate sentence embeddings locally and test embedding
   properties (similar sentences → high cosine similarity; dissimilar → low).
   `sentence-transformers`/`torch`/`transformers` were not installed and could not
   be `pip install`ed (no network access in this account); built real local
   embeddings instead with TF-IDF + Truncated SVD (LSA, via scikit-learn, already
   installed), empirically tuned (`n_components=8`) against a real 30-sentence/
   5-category test corpus with measured nearest-neighbor retrieval accuracy
   (36.7%, vs. 20% random-chance baseline). See
   `projects/02-embeddings-semantic-search/`, 12/12 tests passing. *(Done — Day 4 AM)*
9. [x] Simple semantic search project over a small free text dataset using the
   Milestone 8 embeddings + a vector index (FAISS or Chroma, local). FAISS/Chroma
   unavailable (no network access to install); built a real from-scratch
   brute-force vector index (`VectorIndex`, numpy) with the same API shape as
   `IndexFlatIP`, reusing Milestone 8's embedder unchanged. 60-document/
   60-query evaluation corpus, precision@1 = 0.900 (54x random baseline).
   See `projects/03-semantic-search-engine/`, 21/21 tests passing.
   *(Done — Day 4 PM)*
10. [x] AWS fundamentals project #1: an S3-style storage workflow against **LocalStack**
    (free, local AWS emulation) — upload/list/retrieve artifacts from Milestone 3's model,
    with tests against the emulator (document clearly that it's emulated, not a real
    billed AWS account). Neither `boto3` nor `localstack` were installable (no network
    access to PyPI), and the real `localstack/localstack` Docker image couldn't be pulled
    either (no network access to Docker Hub, confirmed via a real 403). Built a real,
    tested Flask-based S3-REST emulator (`src/s3_emulator.py` + `src/storage.py`) and a
    `requests`-based client whose method names/kwargs deliberately copy boto3's real S3
    client (`src/s3_client.py`), then ran the actual workflow — uploaded Project 01's real
    `.joblib`/`.json` artifacts, listed them, retrieved them, verified SHA-256 integrity —
    over a real local HTTP server. See `projects/04-aws-s3-storage-workflow/`, 47/47 tests
    passing. *(Done — Day 5 AM)*
11. [x] GCP fundamentals project #1: an equivalent small workflow using GCP's free tier
    or a local emulator, chosen based on what's genuinely free with no billing enabled.
    `gcloud`/`gsutil` are installed but no GCP credentials are configured and the agent
    proxy blocks `*.googleapis.com` (confirmed with a real 403, not assumed); built a
    real, tested GCS-shaped emulator + client instead (generation numbers, base64
    MD5/CRC32C — genuinely different object-identity semantics from Milestone 10's S3
    emulator, not a renamed copy). See `projects/05-gcp-storage-workflow/`, 55/55 tests
    passing. *(Done — Day 5 PM)*
12. [x] API design & testing deep dive: add auth-free rate limiting/validation
    middleware to the Milestone 3 API, with negative-path tests. Per-client-IP
    sliding-window rate limiter (429 + Retry-After, X-RateLimit-* headers,
    `/health` exempt) plus Werkzeug `MAX_CONTENT_LENGTH`-based oversized-body
    rejection (413). See `service/middleware.py`, 87/87 tests passing (25 new:
    15 unit tests with a fake injectable clock + 10 Flask-integration tests).
    *(Done — Day 6 AM)*
13. [x] CI-style local check: a script (`scripts/check.sh` or similar) that runs lint +
    tests + a basic security/secret-scan, runnable locally even without GitHub Actions
    connected yet. Built `scripts/check.sh` (bash entrypoint) -> `scripts/ci_check.py`
    (auto-discovers every `projects/*/` with a `tests/` dir, runs `ruff check .` +
    `pytest tests/ -q` for each) + `scripts/secret_scan.py` (hand-rolled regex scanner;
    `bandit`/`detect-secrets`/`gitleaks` all unavailable, no PyPI access — ruff's
    bandit-derived `S` rules cover the gap partially, this scanner covers the rest:
    AWS keys, PEM blocks, GitHub/Slack tokens, generic `api_key`/`password` literals).
    Added a shared repo-root `pyproject.toml` ruff config used by all 5 existing
    projects + `scripts/` itself; fixed every real pre-existing lint finding it
    surfaced (dead code in `pipeline.py`, unused imports, unsorted imports) across
    all 5 projects, with 12/12 new scanner tests plus all 222 pre-existing project
    tests re-verified passing after the fixes. See `scripts/README.md`.
    *(Done — Day 6 PM)*
14. [x] Logging & observability basics: structured logging for the Milestone 3 service,
    tested for correct log output on success/failure paths. `structlog`/`python-json-
    logger` not installed and not installable (same network constraint as every prior
    substitution); built a real NDJSON (`service/logging_config.py`'s `JSONFormatter`)
    structured-logging layer on the standard-library `logging` module instead — a
    request ID per request (echoed as `X-Request-ID`), log level following HTTP status
    class (INFO/WARNING/ERROR), and a deliberate choice to never log raw feature values
    or predictions. 15/15 new tests passing (102/102 total for the project), all
    asserting against real parsed JSON log output. See
    `projects/01-classical-ml-pipeline/service/logging_config.py` and
    `tests/test_logging.py`. *(Done — Day 7 AM)*
15. [x] Phase 1 capstone: tie Milestones 3–14 together into one coherent
    "productionized classical ML service" project with a top-level README tying the
    pieces together. Built `scripts/run_capstone_pipeline.py` (a real 6-stage
    end-to-end run: validated training -> tuned/tracked experiment -> live
    service traffic through rate limiting + structured logging -> artifact
    upload to both emulated S3 and GCS -> repo-wide CI gate) and 3 new
    integration tests (`tests/test_capstone_integration.py`) proving the
    *seams* between milestones, not just each milestone in isolation —
    including a real packaging bug (sibling projects' `src` package name
    collision) found and worked around while building it. 105/105 project
    tests passing, all 5 projects + secret scan green. *(Done — Day 7 PM)*

## Phase 2 — Applied NLP, RAG & Vector Databases (Milestones 16–30, ~Days 8–15)
16. [x] Document ingestion & chunking pipeline (free local text data) with tests for
    chunk boundaries and metadata preservation. Built two real strategies
    (`chunk_fixed_size`, character windows + overlap; `chunk_by_sentences`,
    whole-sentence packing that never splits a sentence, with a single
    oversized sentence kept whole rather than truncated) over a 5-document
    free local corpus written for this project. `nltk`/`spacy` unavailable
    (no network access to install, same substitution discipline as every
    prior milestone); built a regex-based sentence splitter instead,
    tested against the one real false-split case in this repo's own text.
    See `projects/06-document-ingestion-chunking/`, 35/35 tests passing.
    *(Done — Day 8 AM)*
17. [x] Vector database project: index Milestone 16's chunks in Chroma or FAISS;
    test retrieval relevance on known query/answer pairs. `chromadb`/`faiss`
    unavailable (no network access, same substitution discipline as every
    prior milestone); built a real, persistent, Chroma-API-shaped vector
    store (`src/chroma_store.py`, SQLite-backed, with real cross-process
    persistence proven via `subprocess`) rather than reusing Milestone 9's
    FAISS-shaped index unchanged, since Chroma's document/metadata-oriented
    API is the architecturally distinct, more common real choice for RAG
    chunk retrieval specifically. Indexed the 25 sentence-aware chunks from
    Milestone 16's corpus with a freshly-refit Milestone 8 embedder
    (`n_components=16`, empirically swept 4-24), evaluated against 16 real
    hand-labeled query/answer pairs: hit_rate@1 = 0.9375, mean recall@3 =
    1.0, MRR = 0.9688. See `projects/07-vector-db-chunks/`, 50/50 tests
    passing. *(Done — Day 8 PM)*
18. [x] Local/free-tier LLM integration (e.g. a small local model via `transformers`/
    `llama.cpp`, or a free-tier hosted API requiring no billing) for answer generation.
    `transformers`/`torch`/`llama-cpp-python` unavailable and a live hosted-API call was
    network-rejected (same substitution discipline as every prior milestone). Built a
    real, from-scratch local generative language model (`src/ngram_lm.py`, word-level
    n-gram with stupid-backoff smoothing, temperature sampling, perplexity evaluation)
    to demonstrate real LLM-integration mechanics, plus a context-grounded extractive
    answer generator (`src/answer_generator.py`) as the backend actually used for RAG
    answers, both behind a shared `LLMClient` interface for a future real model to slot
    into. grounded_and_relevant_rate = 1.0 over Milestone 17's 16 hand-labeled eval
    queries; caught and fixed a real citation bug (provenance metadata used instead of
    per-document identity) via a failing integration test. See
    `projects/08-local-llm-generation/`, 33/33 tests passing. *(Done — Day 9 AM)*
19. [x] Full RAG pipeline: retrieval (M17) + generation (M18), end-to-end tested.
20. [x] RAG evaluation harness: retrieval precision/recall and basic answer-grounding
    checks (e.g. citation/source overlap) with a small labeled eval set. Built
    `projects/09-rag-pipeline/src/rag_eval_harness.py`: reuses Milestone 17's
    retrieval metrics (hit_rate@1, precision@k, recall@k, MRR) unchanged, plus
    new citation-precision/citation-recall/groundedness checks scored against
    one real `RagPipeline.ask()` call per query (not a second, separate
    retrieve-only call). Designed as a small, generic, reusable module future
    RAG projects (M21, M23) can depend on directly. Real results over
    Milestone 17's 16 hand-labeled queries: hit_rate@1 = 0.9375, mean citation
    precision = 0.7812, mean citation recall = 1.0, grounded_rate = 1.0. See
    `projects/09-rag-pipeline/README.md`'s "Milestone 20" section, 39/39
    project tests passing. *(Done — Day 9 AM)*
21. [x] LangChain project: rebuild or extend the Milestone 19 RAG pipeline using
    LangChain's abstractions; compare trade-offs vs. the hand-rolled version in the
    project README. `langchain`/`langchain_core` unavailable (no network access to
    PyPI, same substitution discipline as every prior milestone); reimplemented the
    real public LCEL API shape from scratch (`Runnable`, `\|` pipe composition,
    `RunnableParallel`/`RunnablePassthrough`/`RunnableLambda`, `PromptTemplate`,
    `StrOutputParser`, `AIMessage`) and rebuilt the Milestone 19 RAG pipeline as a
    real piped chain over the *same* Milestone 17 vector store and Milestone 18
    extractive generator. Measured 16/16 answer-for-answer identical results vs.
    Milestone 19's hand-rolled pipeline over the same 16 hand-labeled eval queries,
    with real trade-offs (debuggability, swappability, boilerplate) documented in
    the project README. See `projects/10-langchain-rag/`, 43/43 tests passing.
    *(Done — Day 9 PM)*
22. [x] Prompt engineering & testing: a small test suite that checks LLM output
    structure/constraints (e.g. valid JSON, required fields) across prompt variants.
    Built a real JSON-contract validator (`src/schema.py`), 4 real prompt variants
    from "strict JSON only" to a deliberately vague negative control
    (`src/prompts.py`), a robust 3-strategy JSON extractor (`src/output_parser.py`),
    and a contract-test harness (`src/contract_tester.py`) run against the real
    Milestone 19 `RagPipeline` over Milestone 17's real 16-question eval set. Real
    measured result: the 3 explicit variants each reach 100% parse+schema-valid —
    each via a *different* one of the 3 extraction strategies — while the vague
    variant fails all 16/16, a genuine negative-control finding. See
    `projects/11-prompt-engineering-testing/`, 49/49 tests passing.
    *(Done — Day 10 AM)*
23. [x] Multi-document RAG with source attribution surfaced in the API response.
    Built `projects/12-multi-document-rag-attribution/`: a new `attribution.py`
    module that reuses Milestone 18's exact scoring primitives (by import, not
    copy) but groups selected answer sentences by `doc_id` instead of
    flattening them, a `MultiDocRagPipeline` wrapper (raises the default
    `n_results` to 5 specifically to give cross-document questions a real
    chance to surface >1 document), and a Flask `/query` API whose JSON
    response carries structured per-document attribution (`sources[]` with
    `doc_id`, `title`, `sentences`, `top_relevance`, `mean_relevance`,
    plus top-level `document_count`/`is_multi_document`) instead of a
    flattened source-name list. 4 new hand-labeled cross-document eval
    queries all came back genuinely multi-document (3/4 exact doc-pair
    match, 1/4 honest partial overlap, explained in the project README);
    13/16 of Milestone 17's full eval set also came back multi-document at
    this project's higher `n_results`, a real, reported precision-vs-coverage
    trade-off. See `projects/12-multi-document-rag-attribution/`, 47/47 tests
    passing. *(Done — Day 10 PM)*
24. [x] Caching layer for repeated queries/embeddings (free, local — e.g. SQLite or
    disk cache) with tests proving cache hits avoid redundant LLM calls. Built
    `projects/13-caching-layer/`: a generic stdlib-only `SqliteCache` (real
    disk persistence, proven via close+reopen), a `CachingEmbedder` wrapping
    Milestone 8's embedder with per-sentence caching keyed by a fitted-embedder
    fingerprint, and a `CachingRagPipeline` wrapping Milestone 19's `RagPipeline`
    with full-answer caching keyed by normalized question + n_results. Real
    demo: repeating all 16 Milestone 17 eval questions dropped real `.ask()`
    calls from 16 to 0 (116.8x wall-clock speedup); a brand-new pipeline +
    cache instance pointed at the same file answered the first question with
    zero real calls, proving cross-process persistence. See
    `projects/13-caching-layer/`, 33/33 tests passing. *(Done — Day 11 AM)*
25. [x] RAG API service: wrap Milestone 19/21 in a FastAPI service with tests.
    FastAPI still uninstallable in this offline environment (re-checked this
    session); built with Flask + Pydantic, same substitution as Milestones 3
    and 19. Added the production hardening Milestone 19's README explicitly
    deferred here: sliding-window rate limiting and structured JSON logging
    (both imported unchanged from Milestones 12/14), plus a request-size
    ceiling. One `/query` endpoint routes to either Milestone 19's imperative
    `RagPipeline` or Milestone 21's LCEL `LangChainRagApp` via an `engine`
    field, so both are reachable and comparable behind the same hardened
    surface. See `projects/14-rag-api-service/`, 36/36 new tests passing.
    *(Done — Day 11 PM)*
26. [x] AWS project #2: free-tier-eligible or LocalStack-based storage/queue for the
    RAG pipeline's document ingestion (e.g. an SQS-style queue emulation).
    `boto3`/`localstack` both still uninstallable in this offline environment
    (re-checked this session); built a real, from-scratch SQS emulator (queue
    CRUD, send/receive/delete, visibility timeouts, receipt-handle staleness
    rejection, dead-letter redrive) plus a boto3-shaped `SqsClient`, the same
    S3-emulator pattern Milestone 10 established for storage, applied here to
    queueing. Wired it in front of Milestone 16's real chunking pipeline and
    proved — with a real, deliberately malformed "poison" document mixed into
    the real corpus — that good documents get ingested while the poison one
    is isolated to the DLQ after exceeding `max_receive_count`, not lost and
    not blocking the others. See `projects/15-aws-sqs-ingestion-queue/`,
    45/45 new tests passing. *(Done — Day 12 AM)*
27. [x] GCP project #2: equivalent managed-ish component on GCP's free tier/emulator for
    the RAG pipeline (e.g. a free-tier Cloud Run-style deploy or local emulator).
    Checked real `gcloud` CLI (installed, but no authenticated account and
    `gcloud auth login` needs an interactive flow unavailable in this
    unattended session), the real `google-cloud-run` Python client (not
    installed, no PyPI network access), and a local Docker daemon (docker
    CLI present, no daemon socket) — all three genuinely unavailable, so
    built a real, from-scratch Cloud Run emulator instead: immutable
    revisions, atomic traffic splitting (canary releases), concurrency-based
    autoscaling with a hard `max_instances` ceiling, real scale-to-zero with
    a `min_instances` floor, and measured cold-start-vs-warm-reuse latency.
    Deployed Milestone 25's *real* RAG API service through it end to end —
    real engines, real `/health` and `/query` routes, a real canary rollout
    at 20% traffic converging to ~80/20 over 100 requests, a deliberately
    broken revision correctly rejected by its readiness probe before ever
    touching live traffic, and a real rollback. See
    `projects/16-gcp-cloud-run-deploy/`, 26/26 new tests passing (18 against
    the emulator with fast fakes, 6 against the gcloud-shaped client, 2
    deploying the real Milestone 25 app). *(Done — Day 12 PM)*
28. [x] Vector DB deep dive: compare two vector stores (e.g. FAISS vs. Chroma) on the
    same dataset — indexing speed, recall, memory — documented with real numbers.
    Benchmarked Milestone 9's FAISS-`IndexFlatIP`-shaped `VectorIndex` against
    Milestone 17's Chroma-shaped `ChromaLikeClient`/`Collection`, both fed the
    *identical* embedded vectors in one process, plus a second comparison of
    sentence-aware vs. fixed-size chunking retrieval quality (explicitly
    deferred to this milestone by Milestone 17's README). See
    `projects/17-vector-db-deep-dive/`, 12/12 new tests passing; also fixed a
    real flaky concurrency test and 3 lint findings left over from Milestone
    27. *(Done — Day 14 AM)*
29. [x] Guardrails/safety checks for RAG answers (e.g. refuse to answer outside the
    indexed corpus; tested with in-domain and out-of-domain queries).
    Built a `GuardrailedRagPipeline` wrapping Milestone 19's `RagPipeline`
    with three checks (retrieval confidence, corpus-vocabulary overlap,
    post-generation groundedness); found and documented a real embedder
    failure mode where an out-of-domain query scored 0.9577 cosine
    similarity against an unrelated chunk, which the similarity threshold
    alone can't catch but the new vocabulary-overlap check does. See
    `projects/18-rag-guardrails/`, 52/52 new tests passing (empirical
    threshold sweep: refuse_precision=1.0, refuse_recall=0.933 at the
    chosen defaults). *(Done — Day 14 PM)*
30. [x] Phase 2 capstone: a polished, documented RAG application combining
    Milestones 16–29 into one deployable (locally) project.
    Built `CapstoneRagPipeline`: Milestone 29's guardrailed pipeline
    wrapped in a Milestone 24 query cache (caching the *guarded* answer,
    including refusals — new, not in any prior milestone), with a real
    Milestone 26 SQS-emulator server wired to actually extend the live
    Milestone 17 vector index on successful ingestion (also new — M26
    never touches a running index). Hardened with the same Milestone 25
    API treatment (rate limiting, size limits, structured logging).
    Re-ran Milestone 29's own 31-query eval set through the combined
    system: identical precision/recall, refusal verdicts stable cold vs.
    cached warm pass, ~91x avg-latency speedup on the warm pass, 0 extra
    real `ask()` calls. Found and documented a genuine limitation: newly
    ingested documents with wholly novel vocabulary can still fail the
    vocabulary-overlap guardrail (embedder fit once at cold start, never
    re-fit) — reproduced with a real ingested document, asserted in
    tests, not silently fixed. See `projects/19-phase2-rag-capstone/`,
    27/27 new tests passing. Docker/Compose files provided for local
    deployment; not daemon-verified in this sandbox (no reachable Docker
    daemon — checked directly), honestly labeled as such. *(Done — Day 15 AM)*

## Phase 3 — AI Agents, LangGraph & Tooling (Milestones 31–45, ~Days 15–23)
31. [x] Tool-using agent basics: a single-tool agent (e.g. calculator or the Milestone 25
    RAG API as a tool) with tested function-calling/parsing.
    Built `SingleToolAgent` + `FunctionCallPlanner` wrapping Milestone 25's
    real, unmodified RAG API `POST /query` as one real tool
    (`RagQueryTool`, called through Flask's real `test_client()`), with a
    real OpenAI/Anthropic-shaped `ToolSpec`/`FunctionCall` contract (name,
    description, JSON-Schema-style parameters; `{name, arguments}`
    tool-call output). No hosted LLM reachable (checked directly — see
    project README), so the plan/route decision is a real, deterministic,
    keyword/regex-based stand-in, with its real decision boundary (incl.
    one honestly-documented cosmetic limitation, pinned by a regression
    test) measured and reported rather than oversold. Known-topic
    keywords are derived live from Milestone 16's real indexed corpus
    titles, never hand-typed. See `projects/20-tool-using-agent-basics/`,
    49/49 new tests passing (repo-wide: 20 projects, 819 tests, all
    green). *(Done — Day 15 PM)*
32. [x] Multi-tool agent: 2–3 tools, tested tool selection logic.
    Built `MultiToolAgent` + `MultiToolPlanner`, extending Milestone 31's
    `SingleToolAgent`/`FunctionCallPlanner` design (imported, not copied)
    with a second, genuinely different tool: `CalculatorTool`, a real
    from-scratch safe-arithmetic evaluator (AST-allowlist over `eval()`,
    with a separate resource-exhaustion cap on exponentiation operands).
    `MultiToolPlanner` adds the real tool-*selection* logic a single-tool
    agent never needed — a tested, documented priority rule (valid
    arithmetic wins over ML-topic-keyword routing when both signals are
    present) decides which of the two non-overlapping-domain tools (or
    neither) a message routes to. See `projects/21-multi-tool-agent/`,
    78/78 new tests passing (repo-wide: 21 projects, 897 tests, all
    green). *(Done — Day 16 AM)*
33. [x] LangGraph project: model the Milestone 32 agent as an explicit graph
    (state machine) with tested transitions, including an error/retry path.
    `langgraph` not installed and unreachable (no network) -- reimplemented
    the real `langgraph.graph` public API shape from scratch
    (`StateGraph`/`START`/`END`/`add_node`/`add_edge`/
    `add_conditional_edges`/`.compile()`/`.invoke()`/`GraphRecursionError`)
    in `src/langgraph_shim.py`, then built a real graph (`plan` ->
    `direct_reply`|`execute_tool` -> `render`, with an
    `execute_tool -> execute_tool` retry self-edge and a `give_up` node)
    wrapping Milestone 32's unchanged `MultiToolPlanner`/tools. Parity-
    tested against the real `MultiToolAgent` (identical routing + replies
    over the same fixed conversation) and the error/retry path driven by
    real injected tool exceptions (`FlakyTool`, `AlwaysFailTool`):
    retry-then-succeed, retries-exhausted give-up, and proof that an
    ordinary (non-transient) failure like division by zero is never
    retried. See `projects/22-langgraph-agent/`, 21/21 new tests passing
    (repo-wide: 22 projects, 918 tests, all green). *(Done — Day 16 PM)*
34. [x] Agent error recovery: inject failures (bad tool output, timeout) and verify the
    agent retries/falls back correctly, with tests proving it.
    Built `projects/23-agent-error-recovery/`, extending Milestone 33's
    `agent_graph`/`langgraph_shim` (imported, not copied) with two new,
    real failure classes beyond Milestone 33's exception-only retry path:
    a real wall-clock timeout (`timeout_wrapper.py`, `ThreadPoolExecutor`
    + `future.result(timeout=...)`, proven preemptive via real elapsed-
    time measurement, not just "the code looks right") and a real output-
    schema validator per tool (`output_validation.py`) that catches a
    tool call that reports success but returns a malformed payload.
    Retries-exhausted now routes to a new `fallback` node with a real,
    tool-specific degraded response, observably different from Milestone
    33's generic give-up message (own test asserts the generic string
    never appears in a fallback reply). Building this surfaced and fixed a
    real cross-milestone bug: running tool calls on a worker thread broke
    Milestone 17's SQLite-backed vector store (`sqlite3.ProgrammingError:
    SQLite objects created in a thread can only be used in that same
    thread`), fixed at the source (`check_same_thread=False` + a shared
    `threading.Lock` in `projects/07-vector-db-chunks/src/chroma_store.py`)
    rather than worked around. See `projects/23-agent-error-recovery/`,
    39/39 new tests passing (repo-wide: 23 projects, 957 tests, all green
    via `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 17 AM)*
35. [x] Agent + RAG integration: an agent that uses the Phase 2 RAG pipeline as one of
    its tools, tested end-to-end. Honest finding: Milestones 31-34 already built the
    integration itself (`RagQueryTool` wraps the real Milestone 25 Flask API); this
    milestone's real, new work is a dedicated end-to-end test suite (routing-boundary
    tests against the full hand-labeled query set, a direct-vs-routed consistency
    check, a mixed multi-turn session) and a real latency/routing-accuracy benchmark.
    Running the full in-domain query set end-to-end (never done before) found and fixed
    a real routing bug: a corpus-derived plural keyword ("embeddings") never matched a
    real singular question ("What is a text embedding?"), fixed at the source in
    `projects/20-tool-using-agent-basics/src/function_calling.py` with a minimal,
    tested `_singular_variant` helper. Routing accuracy on the real in-domain set went
    13/16 -> 16/16. See `projects/24-agent-rag-integration/`, 56/56 new tests passing
    (repo-wide: 24 projects, 1,014 tests, all green via `python3 scripts/ci_check.py`
    -- lint clean, secret scan clean). *(Done — Day 17 PM)*
36. [x] Planning agent: a task-decomposition agent that breaks a multi-step request into
    sub-tasks, tested on a few real multi-step prompts.
    Built `task_decomposer.py` (a prioritized, single-strategy-wins
    regex-based splitter: numbered list > semicolon > question-sentences >
    "then" > "also" > "and"+opener-word, each with documented known
    false-positive/negative limitations) and `PlanningAgent`
    (`planning_agent.py`), which runs each decomposed sub-task through
    Milestone 34's unchanged error-recovery graph and synthesizes a
    numbered combined reply, with an exact single-sub-task pass-through so
    it's a strict superset of the prior agent. Running the real demo
    script surfaced two honest, pre-existing router gaps (a keyword miss
    for "data leakage," a phrase-match miss for "tell me X" vs. "tell me
    about X") rather than hiding them behind special-cased sub-task
    handling. See `projects/25-planning-agent/`, 40/40 new tests passing
    (repo-wide: 25 projects, 1,054 tests, all green via
    `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 18 AM)*
37. [x] Memory/state for agents: short-term conversational state across turns, tested for
    correct context carry-over and correct reset.
    Built `ConversationMemory` (remembers the last successful calculator
    result and the last successful knowledge-base question, both
    persisting until overwritten by a new result of that same kind or
    cleared by an explicit `reset()`) and `ConversationalAgent`, which
    resolves a "that"/"it" follow-up into a plain, self-contained message
    (e.g. "multiply that by 2" -> "(8.0) * (2)") *before* handing it to
    Milestone 36's unchanged `PlanningAgent` -- no routing logic in any
    earlier milestone was modified. A reference with nothing to resolve
    against gets a direct, honest explanation instead of a confusing
    generic reply. Found and documented (not fixed, out of this
    milestone's scope) a pre-existing routing gap: "What is a vector
    database?" doesn't route to the knowledge-base tool through the
    unmodified Milestone 31/32 router, reproduced directly against
    `PlanningAgent` alone. See `projects/26-agent-memory/`, 53/53 new
    tests passing. *(Done — Day 18 PM)*
38. [x] Agent observability: structured tracing of each agent step (tool calls, inputs,
    outputs) for debuggability, tested for completeness.
    Built `Tracer`/`TraceEvent` (an append-only, JSON-serializable
    structured log of timestamped steps) and `TracedTool`, a transparent
    wrapper around any real tool slotted into Milestone 36's one existing
    caller-supplied-`tools` seam (`build_default_planning_agent`) with zero
    changes to any Milestones 31-37 code. `ObservableAgent` wraps a fresh
    `PlanningAgent` built from `TracedTool`-wrapped tools and records
    `decompose`/`tool_call`/`subtask_result`/`final_reply` steps per run.
    Completeness proven the honest way: a `FlakyTool` test double counts
    its own real invocations independently of the tracer, and the real
    number of `tool_call` trace events (including every retry attempt) is
    asserted equal to that ground-truth counter, for both the
    retry-then-succeed and retries-exhausted paths -- stronger than an
    "at least one event" check. A parity test also proves tracing changes
    nothing: a traced and an untraced run of the same message produce a
    byte-identical `PlanningResult`. See `projects/27-agent-observability/`,
    17/17 new tests passing (repo-wide: 27 projects, all green via
    `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 19 AM)*
39. [x] MLOps: model/version registry for the agents' underlying models/prompts
    (lightweight, local), with tests for correct version resolution. Built
    `projects/28-model-prompt-registry`: a generic `ModelVersionRegistry`
    (active/latest/exact-version resolution, promotion, rollback) versioning
    two real artifacts -- Milestone 8's `ExtractiveAnswerGenerator` config
    and Milestone 36's decomposer opener-word "prompt" -- with a real v2 of
    each (higher-recall generator; opener list that closes Milestone 36's
    own documented recall gap). 39/39 new tests passing (repo-wide: 28
    projects, 1037+ tests, all green via `python3 scripts/ci_check.py` --
    lint clean, secret scan clean). *(Done — Day 19 PM)*
40. [x] API layer for the Phase 3 agent (FastAPI), tested like Milestone 25.
    FastAPI still uninstallable (re-checked this session, same offline
    constraint as every prior API milestone); built with Flask + Pydantic,
    same substitution as Milestones 3/19/25. Built `projects/29-agent-api-service`:
    a new `TracedConversationalAgent` chaining two existing seams
    (Milestone 36's `build_default_planning_agent(tools, ...)` and
    Milestone 37's `ConversationalAgent(planning_agent=...)`) so every
    session gets Milestone 38-style tracing *and* Milestone 37's "that"/"it"
    memory together for the first time, plus a session-based, hardened
    Flask API (`SessionStore`, rate limiting/size limits/structured logging
    reused unchanged from Milestones 12/14/25) exposing it over HTTP.
    Shared, process-wide tool instances (built once) vs. per-session
    tracers/agents (rebuilt cheaply per session) keeps Milestone 25's real
    RAG-pipeline build cost paid exactly once regardless of session count.
    Found and fixed a real cross-project `sys.modules` name-collision bug
    this session (three of this repo's existing flat module names --
    `agent_access.py`, `app.py`, `api_schemas.py` -- silently shadowed the
    ones this project's own dependency chain needed), documented in the
    project README as a real, reproducible trap of this repo's own import
    convention. 50/50 new tests passing (repo-wide: 29 projects, all green
    via `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 20 AM)*
41. [x] AWS project #3: event-driven piece (e.g. Lambda-style function via LocalStack)
    triggered by the agent pipeline, tested against the emulator.
    boto3/LocalStack still uninstallable (re-checked this session, same offline
    constraint as every prior AWS substitution). Built `projects/30-agent-event-pipeline`:
    a new `lambda_emulator.py`/`lambda_http_emulator.py` (the latter reusing
    the real AWS Lambda invoke path, `POST /2015-03-31/functions/<name>/invocations`,
    unlike the S3/SQS emulators' invented routes) plus a new
    `EventSourceMapping` that polls Milestone 26's real `SqsBackend`/`SqsQueue`
    (completely unchanged) and invokes a registered Lambda-style function per
    message -- reusing Milestone 26's redrive-before-receive ordering and its
    real visibility-timeout/dead-letter-queue machinery rather than
    reimplementing retry logic. `AgentEventPipeline` wires a real Milestone 40
    `TracedConversationalAgent` (unchanged) so every conversation turn
    publishes a real event (tool used, reference-resolved flag, trace event
    count) that a Lambda-style analytics handler consumes into an aggregated
    `AnalyticsStore` -- proven end-to-end, not just per-component, including a
    test that walks three real polling passes to a genuine DLQ redrive. 43/43
    new tests passing (repo-wide: 30 projects, all green via
    `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 20 PM)*
42. [x] GCP project #3: equivalent event-driven/serverless piece on GCP free tier or
    emulator for the agent pipeline. `google.cloud`/`functions-framework` still
    uninstallable offline (re-checked this session, same constraint as every
    prior cloud substitution), and GCP's own real local Pub/Sub emulator is a
    Java jar bundled with `gcloud`, also unfetchable offline. Built
    `projects/31-agent-gcp-event-pipeline`: a real, from-scratch `pubsub_emulator.py`
    (native multi-subscription fan-out, per-subscription ack deadlines, an
    explicit immediate `nack()` RPC, delivery-attempt-keyed dead-lettering to a
    plain dead-letter *topic*) and `cloud_function_emulator.py` (the real 2nd-gen
    Pub/Sub-triggered CloudEvent contract, including the documented
    base64-encoded `message.data` gotcha) wired together by `pubsub_event_trigger.py`.
    `AgentGcpEventPipeline` reuses Milestone 40's real `TracedConversationalAgent`
    (unchanged) and Milestone 41's own unchanged JSON event-payload functions, and
    publishes each turn **once** to a topic with **two** independent subscriptions
    (`agent-turn-analytics-sub`, `agent-turn-audit-log-sub`) feeding two
    independent Cloud-Function-style consumers -- the one genuinely new
    capability this milestone demonstrates that Milestone 41's single-queue AWS
    pipeline has no equivalent for without a second publish call. Found and fixed
    a real bug this session: `PubSubEventTrigger.drain()` wasn't aggregating
    `dead_lettered_message_ids` across passes, caught by a test asserting the
    dead-letter walkthrough's end-to-end outcome rather than only per-pass
    behavior. 44/44 new tests passing (repo-wide: 31 projects, all green via
    `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 21 AM)*
43. [x] Security basics for agents: input sanitization against prompt injection in tool
    inputs, tested with adversarial-style inputs. Built
    `projects/32-agent-prompt-injection-defense`: a signature/heuristic
    `injection_detector.py` (6 real attack families, weighted patterns, max-
    not-summed risk scoring) behind `SanitizingTool` (wraps Milestone
    31/32's real, unmodified `RagQueryTool`/`CalculatorTool` the same
    "wrap, don't edit" way Milestone 38's `TracedTool` already does for
    tracing) for *direct* injection, plus `output_scanner.py` for *indirect*
    injection via a malicious document actually inserted into a real live
    vector store (Milestone 30's own runtime-ingestion code path). Real,
    measured results: 20/20 adversarial payloads blocked before the real
    tool ever ran, 10/10 of Milestone 17's real benign questions passed
    through and were genuinely answered. See
    `projects/32-agent-prompt-injection-defense/`, 30/30 new tests passing
    (repo-wide: 32 projects, all green via `python3 scripts/ci_check.py` --
    lint clean, secret scan clean). *(Done — Day 21 PM)*
44. [x] Load/stress-style test (local, free) of the agent API to document realistic
    latency/throughput characteristics — real numbers, not estimates.
    Built `projects/33-agent-api-load-test`: `LiveServer` serves the real,
    unmodified Milestone 40 Flask app via Werkzeug's real dev server on a
    real localhost socket (Flask's own `test_client()`, used by every
    prior API milestone's tests, never touches a real socket and can't
    answer a real concurrency question), driven by a real
    `ThreadPoolExecutor` + `requests` load generator across four realistic
    session-based workloads (health check, calculator chat, RAG chat,
    mixed chat) at concurrency 1/5/10/25/50. Real measured results: 0
    errors across the whole throughput sweep; throughput plateaus around
    400-600 rps per workload (matched against Werkzeug's own documented
    single-process-dev-server limitation, not treated as an unexplained
    number); RAG conversations consistently the most expensive path (p99
    235.7ms vs. 129.9ms for calculator-only at concurrency 50); a
    dedicated burst scenario against the API's real default rate limit
    (60 req/60s) produced exactly 60 successes and 40 real HTTP 429s out
    of 100 attempted requests. A genuine concurrency-proof test (20
    concurrent real requests to a throwaway fixed-0.2s-sleep endpoint
    finish in ~1x that window, not ~20x) backs the harness itself,
    separately from `metrics.py`'s pure percentile/throughput math (tested
    against hand-computed values, no network/threads). See
    `projects/33-agent-api-load-test/`, 30/30 new tests passing (repo-wide:
    33 projects, all green via `python3 scripts/ci_check.py` -- lint
    clean, secret scan clean). *(Done — Day 22 AM)*
45. [x] Phase 3 capstone: a documented, tested multi-tool LangGraph agent service
    combining Milestones 31–44.
    Built `projects/34-phase3-langgraph-capstone`: a new, genuinely top-level
    `langgraph_shim` graph (`security_gate -> converse -> audit_output`, with
    a conditional `blocked_render` branch) sitting one layer above Milestone
    34's unchanged recovery graph -- a real graph-of-graphs. New adapters
    (`SecurityGuardedTool`, `RegistryDrivenRagTool`, `RegistryPlanningAgent`)
    make Milestone 39's registry genuinely drive live behavior for the first
    time (two different answer-generator versions measurably produce
    different-length RAG answers; two different decomposer-opener versions
    measurably split -- or don't split -- the exact sentence Milestone 36's
    own docstring names as a known gap), and make Milestone 43's injection
    defense catch both a top-level direct-injection message (blocked before
    the planner/tools/memory are ever touched) and a tool-level indirect
    attack (a malicious RAG question routed by the real planner), proven
    against real, not stubbed, routing. Served behind a session-based,
    hardened Flask API reusing Milestone 40's rate-limiting/logging/session
    shape unchanged. See `projects/34-phase3-langgraph-capstone/`, 37/37 new
    tests passing (repo-wide: 34 projects, all green via `python3
    scripts/ci_check.py` -- lint clean, secret scan clean). *(Done — Day 22
    PM)*

## Phase 4 — Capstone, MLOps Polish & Portfolio (Milestones 46–60, ~Days 23–30)
46. [x] Capstone design doc: architecture for one larger agentic-RAG system combining
    Phases 1–3 (classical ML service + RAG + agent), written before coding starts.
    Product framing: "Clinical Research Assistant" (an agent routing between a reused
    RAG tool and a new tool wrapping Project 01's real trained classifier), with the
    key in-process-vs-HTTP tool-composition decision made and justified against
    Milestone 34/44's existing failure-injection/load-test guarantees, a new-vs-reused
    component table, and a session-by-session Milestone 47-56 build plan. See
    `projects/35-capstone-design-doc/README.md` (Mermaid diagram verified to actually
    render via `mmdc`; repo-wide `python3 scripts/ci_check.py` re-confirmed all 34
    existing projects still pass). *(Done — Day 23 AM)*
47. [x] Capstone build part 1: core service skeleton + integration tests scaffolding.
    `projects/36-capstone-service/` created: `capstone_graph.py`'s
    `security_gate -> route -> act -> audit_output` graph built with a
    no-op `act` node (clearly-labeled `"[stub]"` replies, real tool wiring
    starts at Milestone 48), `conftest.py` fixtures for spinning up the
    graph in tests, and a brand-new `routing.py` (`classify_route`) that
    extends Milestone 32's 2-way arithmetic-vs-RAG priority rule to a 3-way
    decision (arithmetic / diagnosis request / research question /
    chitchat fallback) -- no prior milestone ever routed across a
    structured-numeric-input tool and two free-text tools at once. Pinned
    both adversarial "routing ambiguity" cases the Milestone 46 design doc
    flagged in advance (a domain-adjacent question must not be mistaken
    for a classification request) as dedicated regression tests before any
    real tool exists to route to. See `projects/36-capstone-service/`,
    22/22 new tests passing (repo-wide: 35 projects, 1,215 tests, all
    green via `python3 scripts/ci_check.py` -- lint clean, secret scan
    clean). *(Done — Day 23 PM)*
48. [x] Capstone build part 2: wire in the RAG pipeline (Phase 2) as a capstone component.
    `projects/36-capstone-service/`'s `route="research_question"` branch now
    calls a real, live `RegistryDrivenRagTool` (reused byte-for-byte from
    Milestone 45) instead of returning a `"[stub]"` reply -- a real
    research-corpus question produces a cited, guardrail-passed answer
    through this project's *own* top-level graph, not just Milestone 45's
    separate one. Fixed a real module-name collision caught mid-session
    (Milestone 34's `src/` also has its own `capstone_access.py`/
    `capstone_graph.py`; adding it to `sys.path` the usual way silently
    shadowed this project's own modules) by loading `registry_rag_tool.py`
    directly by file path instead. `act_node`'s real-tool call never
    crashes the turn on a tool failure (tested against a fake failing
    tool); `audit_output_node` now scans the tool's real sources/
    supporting sentences instead of always-empty placeholders. See
    `projects/36-capstone-service/`, 6/6 new tests passing (repo-wide: 35
    projects, 1,425 tests, all green via `python3 scripts/ci_check.py` --
    lint clean, secret scan clean). *(Done — Day 24 AM)*
49. [x] Capstone build part 3: wire in the agent/LangGraph layer (Phase 3) as a component.
    `projects/36-capstone-service/`'s `act_node` now has a second real
    tool-composition path: when a message genuinely decomposes into more
    than one sub-task (Milestone 36's `decompose_into_subtasks`, used as a
    cheap pre-check), the whole turn is handed to a lazily-built
    `ConversationalAgent` wrapping Milestone 45's `RegistryPlanningAgent`
    (both reused byte-for-byte), composed over this project's own shared
    `rag_tool` plus a fresh `CalculatorTool` -- this project's second real
    tool. A plain single-intent message still takes the direct,
    single-tool-call path unchanged (zero regressions to Milestone 47/48's
    tests beyond one updated assertion where `calculate`'s stub reply
    became real). Found and documented (not fixed, out of scope) a real
    routing gap: a bare "that"/"it" follow-up with no literal arithmetic
    or question phrasing never reaches the memory-aware agent layer,
    because `routing.classify_route` sends it to `chitchat` first. See
    `projects/36-capstone-service/`, 7/7 new tests passing (repo-wide: 35
    projects, 1,432 tests, all green via `python3 scripts/ci_check.py` --
    lint clean, secret scan clean). *(Done — Day 24 PM)*
50. [x] Capstone build part 4: wire in the classical ML service (Phase 1) as a component.
    `projects/36-capstone-service/`'s `diagnosis_request` branch now calls
    a real `DiagnosisTool` (new in this project) that wraps Project 01's
    own `service.app.create_app()` via `test_client()` -- the same
    in-process, real-WSGI-app wrapping style Milestone 31's `RagQueryTool`
    already established, so Project 01's own Pydantic validation, rate
    limiting, and structured logging all genuinely run on every diagnosis
    call. The genuinely new problem: a diagnosis request needs a
    structurally different input than the other two tools (all 30 of the
    dataset's raw measurements, not one free-text string) -- a new
    `extract_feature_payload` parser reads snake_case `key=value` pairs
    out of the message and a partial payload is reported back as a clear,
    named list of exactly which features are missing, never a crash.
    Deliberately *not* wired into the Milestone 49 agent/planning layer
    (`MultiToolPlanner` hard-requires exactly its existing 2 tool names),
    documented as an honest scope boundary rather than silently dropped.
    See `projects/36-capstone-service/`, 10/10 new tests passing
    (repo-wide: 35 projects, 1,442 tests, all green via `python3
    scripts/ci_check.py` -- lint clean, secret scan clean). *(Done — Day
    25 AM)*
51. [x] Capstone end-to-end test suite across all three integrated components.
    Added `projects/36-capstone-service/tests/test_end_to_end_session.py`:
    7 new tests, each driving a realistic multi-turn, mixed-route
    conversation through one shared, never-rebuilt `deps`/`compiled_graph`
    session (unlike every existing test file's function-scoped,
    single-scenario fixtures) -- proving all three real components
    (RAG, classifier, agent/planning layer) plus chitchat keep working
    correctly *together*, that a blocked message or a diagnosis-input
    failure mid-session never corrupts later turns, that the shared
    `rag_tool`/`diagnosis_tool`/`conversational_agent` are built once and
    reused across a whole session (not per turn), and that conversational
    memory survives unrelated turns running in between. Found no new
    bugs -- all 7 passed on first run, a legitimate "already-built-
    carefully" outcome, not a sign the suite wasn't worth writing (see
    `projects/36-capstone-service/README.md`'s "Milestone 51: proving the
    *session*, not just the components" for why). See
    `projects/36-capstone-service/`, 7/7 new tests passing (repo-wide: 35
    projects, 1,449 tests, all green via `python3 scripts/ci_check.py` --
    lint clean, secret scan clean). *(Done — Day 25 PM)*
52. [x] Capstone MLOps pass: versioning, structured logging, and run metadata across the
    whole capstone (reusing/extending Milestones 5 and 39's patterns). Two
    new modules in `projects/36-capstone-service/src/`: `capstone_
    component_versions.py` extends Milestone 39's `ModelVersionRegistry`
    with a third real component, `diagnosis_model`, resolved from Project
    01's own Milestone 5 `ExperimentTracker.get_best_run()` (a real
    experiment run id + git commit, not an invented version) -- closing
    the one versioned component `DiagnosisTool` (Milestone 50) never
    registered. `capstone_run_tracker.py`'s `CapstoneRunTracker` extends
    Milestone 5's `ExperimentTracker` SQLite+JSONL pattern from "one row
    per training run" to "one row per served turn" -- route, blocked,
    tool success, input/output risk level, real latency, and the active
    component-version snapshot, for every turn. A new `record_run` graph
    node, reached from *both* terminal branches (`blocked_render` and
    `audit_output`), logs every turn automatically, including blocked
    ones, without touching any existing node's logic; `ok` is always
    derived (`(not blocked) and tool_ok`), never trusted from a caller.
    Deliberately did *not* rewire `DiagnosisTool` to load its model via
    the registry -- documented as an honest scope boundary, not a gap.
    See `projects/36-capstone-service/`, 30 new tests passing (82/82 in
    the project; repo-wide: 36 projects, 1,479 tests, all green via
    `python3 scripts/ci_check.py` -- lint clean, secret scan clean).
    *(Done — Day 26 AM)*
53. [x] Capstone deployment packaging: Docker Compose (or equivalent) to run the whole
    capstone locally with one command; documented and tested. Built a
    real Flask HTTP layer (`projects/36-capstone-service/capstone_service/`)
    in front of `run_capstone_turn()` -- `GET /health` + `POST /chat` --
    reusing Project 01's rate limiter/structured logging unchanged for a
    third time; package deliberately named `capstone_service` (not
    `service`) to avoid shadowing Project 01's own `service` package (a
    real import collision hit and fixed, not just anticipated). Added
    `Dockerfile`/`docker-compose.yml` built from the repo root (whole
    portfolio as build context, same pattern Milestone 30 established)
    and `scripts/docker_smoke_test.sh`. Honesty note matching Milestones
    4/30: no Docker daemon is reachable in this sandbox, so the
    containerized path is written-correct but unexecuted here; the real
    Flask dev server was verified directly with real `curl` requests
    (calculate route, chitchat, and a blocked prompt-injection attempt
    all confirmed over a real localhost socket). 10 new tests in
    `tests/test_service.py` (92/92 in the project; repo-wide: 36
    projects, all green via `python3 scripts/ci_check.py` -- lint clean,
    secret scan clean). *(Done — Day 26 PM)*
54. [x] Capstone AWS/GCP integration pass: tie in whichever free-tier/emulated cloud
    pieces from Phases 1–3 make sense for the capstone's actual architecture.
    Two real gaps closed, not a cloud service bolted on arbitrarily: (AWS)
    `capstone_artifact_storage.py` wraps Milestone 4's `S3Storage` engine
    directly (no network -- same engine, not the HTTP/`S3Client` transport)
    to back up Project 01's active diagnosis model into an S3-emulated
    bucket and verify a SHA-256 round trip on every `CapstoneGraphDeps`
    construction -- closing the gap that Milestone 52's `diagnosis_model`
    version record was never cross-checked against the real file on disk.
    (GCP) `capstone_event_notifier.py` reuses Milestone 31/42's Pub/Sub +
    Cloud Function emulator pair (loaded by file path, the same collision-
    avoidance fix Milestone 48 established for `registry_rag_tool.py`) so
    every served turn -- not just the Phase 3 agent's own turns, which is
    all Milestone 42 ever wired -- publishes a real CloudEvent that a real,
    invoked Cloud Function aggregates into a durable
    `reports/capstone_cloud_metrics.json` rollup, a second, independent
    write path from `CapstoneRunTracker`'s own SQLite log of the same
    report. Both surfaced at `GET /health` (`artifact_storage`/
    `cloud_metrics` fields). 24 new tests (116/116 in the project; repo-wide:
    35 projects, all green via `python3 scripts/ci_check.py` -- lint clean,
    secret scan clean). *(Done — Day 27 AM)*
55. [x] Capstone performance & cost-awareness pass: document (without spending money)
    what a real paid deployment would cost/require, so the user can discuss trade-offs
    in interviews — explicitly labeled as analysis, not an actual paid deployment.
    Built `CapstoneLiveServer` (real Werkzeug dev server, real localhost socket,
    adapted from Milestone 44's `live_server.py` to this project's own `create_app`
    signature) with an isolated `CapstoneGraphDeps` (tmp-backed run tracker,
    `verify_artifact_backup=False`, `event_notifier=None`) so benchmark traffic never
    pollutes real on-disk reports. Ran all 5 real routes (health/calculate/chitchat/
    diagnosis/research_question) at concurrency 1/5/10/20 plus a dedicated rate-limit
    burst scenario — zero failed requests anywhere, real default rate limit (60/60s)
    enforced exactly (60 succeeded, 20 got real HTTP 429). Cost estimate (one small
    always-on instance: `t3.medium` ≈ $30/mo AWS, `e2-medium` ≈ $24/mo GCP, every
    usage-based line item sized against this session's own real measured traffic)
    explicitly labeled analysis-only throughout — no cloud account created, no
    resource provisioned, no money spent. See `projects/36-capstone-service/README.md`'s
    "Milestone 55" sections (3 new, real Mermaid diagram verified to render via `mmdc`
    after fixing a real parse error). 3 new tests (119/119 in the project; repo-wide:
    35 projects, all green via `python3 scripts/ci_check.py` — lint clean, secret scan
    clean). *(Done — Day 27 PM)*
56. [x] Capstone security review pass: checklist of what was/wasn't hardened, documented
    honestly (this is a learning portfolio, not a claim of production-readiness).
    Added `projects/36-capstone-service/README.md`'s "Security review (Milestone 56)"
    section: a 14-row checklist (hardened / hardened-with-a-gap / not-applicable /
    not-hardened), every "hardened" row backed by a real passing test, not prose. New
    `tests/test_security_review.py` (11 tests): raw user message never reaches a log
    line or persisted run record (PII-free logging, re-verified at the HTTP layer);
    an unhandled exception returns a flat error with no traceback/exception name/file
    path; `CapstoneRunTracker.get_runs(limit=...)` -- the one hand-built SQL
    interpolation site in the project -- rejects 3 real SQL-injection payloads
    (`DROP TABLE`, etc.) via its `int(limit)` cast, with the table confirmed to
    survive; `/chat` needs no credentials; no CORS headers are ever added; a spoofed
    `X-Forwarded-For` header does not change the rate-limiter's bucket (confirming the
    limiter isn't bypassable that way, while documenting that it also doesn't trust a
    real reverse proxy's forwarded-for header yet); an oversized body is rejected with
    a real 413. Two gaps found and left open on purpose, with reasons written down
    rather than silently skipped: no authentication anywhere in the project (needs a
    real secret -- the user's call per this program's standing rules, not invented and
    committed here) and the Dockerfile has no `USER` directive (runs as root by
    default) -- both logged as concrete, scoped follow-ups. 130/130 passing in the
    project (119 existing + 11 new); repo-wide: 36 projects, 1,527 tests, all green via
    `python3 scripts/ci_check.py` -- lint clean, secret scan clean. *(Done — Day 28 AM)*
57. [x] Full portfolio documentation pass: top-level `README.md` rewritten as a portfolio
    front page linking every project with a one-line pitch each. New `README.md`:
    a "Where to start" section for a first-time reader, a `projects/` link list
    organized by phase (Phase 1-4, 36 projects total, each a one-line pitch plus a
    relative link to its own README), a "What's left (Milestones 57-60)" section, and
    an updated "Automation" section reflecting the twice-daily schedule. Repo-wide
    `python3 scripts/ci_check.py` re-run before writing this entry to confirm the real
    count cited in the new README (36 projects, 1,527 tests, all passing, lint clean,
    secret scan clean) rather than copying a number from memory. *(Done — Day 28 PM)*
58. [x] Interview-prep consolidation: pull every project's "Interview prep" sections into
    one `INTERVIEW_PREP.md` the user can actually study from end to end. Wrote
    `scripts/build_interview_prep.py`, which parses every project README's heading
    structure directly (not a hand-copied list), finds every heading matching
    "Interview prep" (case-insensitive -- some projects, e.g. `01-classical-ml-pipeline`
    and `09-rag-pipeline`, have one per milestone covered in that project, not just one),
    and copies each section's content verbatim into `INTERVIEW_PREP.md` in project order,
    with a table of contents and GitHub-style anchor links. Found 44 "Interview prep"
    sections across all 36 projects (none missing), totaling ~190 real Q&A pairs copied
    with zero content invented for this pass. Re-ran `python3 scripts/ci_check.py`
    repo-wide before and after this change to confirm nothing broke (35 projects, 1,527
    tests, all green, lint clean, secret scan clean -- this milestone only added
    Markdown/one script, so the count is unchanged from Milestone 57). The script is
    committed (not a one-off), so `INTERVIEW_PREP.md` can be regenerated any time a
    project's interview-prep content changes. *(Done — Day 29 AM)*
59. [x] Final test sweep: re-run every project's test suite from a genuinely fresh
    `git clone` (a new session, new container, nothing cached from any earlier run) to
    confirm nothing has silently broken. `python3 scripts/ci_check.py` repo-wide: **35
    projects, 1,527 tests, all passing, lint clean, secret scan clean** -- byte-for-byte
    the same pass count as every prior session since Milestone 53, confirming no drift.
    Verified nothing needed fixing (the milestone's "fix anything that has" branch was
    not triggered); the only changes were the same benign report-artifact regeneration
    side effect (Projects 01/04/05/36) seen in every prior test-sweep session, committed
    on its own. *(Done — Day 29 PM)*
60. [x] Program retrospective: honest `RETROSPECTIVE.md` — what was built (36 projects,
    1,527 tests, ~29.7k lines of source + ~19.9k lines of tests, 84 commits over 29
    days), what's genuinely strong (test discipline, a real capstone integration, an
    honest security review, generated not hand-copied interview prep), what's
    intentionally scoped out (no real billed cloud, no real LLM API calls, no
    authentication, no production deployment — each a deliberate program rule, not a
    gap discovered late), and where the program fell short of its own goals (checked
    `LEARNING_VERIFICATION.md` directly: **44 rows, 0 marked "Verified"** — the
    human-learning loop this program also set out to close did not close, and that's
    named plainly rather than softened). Closes with 7 concrete, prioritized next
    steps beyond the 60 milestones (close the verification loop first, add real auth
    to the capstone, one real free-tier cloud deploy, one real LLM API call behind
    the existing `LLMClient` interface, a depth pass on 2–3 projects, a deliberate-break
    exercise across more projects, an outside review). Repo-wide `python3
    scripts/ci_check.py` re-run from this session's fresh clone before writing this
    entry: 35 projects, 1,527 tests, all green, lint clean, secret scan clean —
    unchanged from Milestone 59, confirming this milestone touched only documentation.
    **This is the 60th and final milestone of the original program.** *(Done — Day 30 AM)*

---
This file tracks the shape/scope of the program; `PROGRESS.md` tracks the ground truth of
what's actually been completed, tested, and verified, session by session.
