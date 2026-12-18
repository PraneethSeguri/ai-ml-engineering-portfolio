# Project 19 — Phase 2 Capstone: a combined, guardrailed, cached, async-ingesting RAG service

**Milestone 30** on the program's `ROADMAP.md`: "Phase 2 capstone: a polished,
documented RAG application combining Milestones 16-29 into one deployable
(locally) project."

## What this does and why (beginner-friendly)

Milestones 16 through 29 each built and tested one real piece of a
retrieval-augmented-generation (RAG) system in isolation: how to chunk
documents, how to embed and index them, how to retrieve and generate an
answer, how to refuse questions the corpus can't answer, how to cache
repeated questions, how to harden an API, how to queue documents for async
processing, and how to compare designs against each other. Each of those
projects deliberately answers one question well.

This project answers a different question: **if you had to actually run
this as one service tomorrow, what would you wire together, and what
would genuinely break if you didn't think it through?** It is not a
restatement of the other 14 projects — it is one running Flask service,
`CapstoneRagPipeline`, that composes the pieces that matter for a real
deployment:

```
new document  --[HTTP POST /ingest]-->  real SQS-style queue (M26)
                                                 |
                                   [HTTP POST /ingest/process]
                                                 v
                             chunk (M16) -> embed (M18) -> add to the
                             already-open vector index (M17), then
                             invalidate the query cache
                                                 |
question ---[HTTP POST /query]--> query cache (M24) --miss--> retrieve
                                                                (M17) +
                                                             extractive
                                                           generate (M18)
                                                                 |
                                                        guardrails (M29):
                                                     retrieval confidence,
                                                     vocabulary overlap,
                                                     answer groundedness
                                                                 |
                                                   answer or refusal, with
                                                 full citations (M23) and
                                                    a full audit report
```

Two things in that diagram do not exist anywhere in Milestones 16-29, and
are this capstone's real, new contribution:

1. **Caching a *guarded* answer, including refusals.** Milestone 24's own
   `CachingRagPipeline` caches the un-guarded `RagAnswer`. Here, a
   repeated out-of-domain question is also answered "no" instantly the
   second time, without re-running retrieval, generation, *and* all three
   guardrail checks again.
2. **Wiring the async ingestion queue to the live index.** Milestone 26
   proves its SQS emulator's reliability machinery (at-least-once
   delivery, dead-lettering) against Milestone 16's chunker in isolation —
   it never touches a running vector `Collection`. Here, a message that
   survives the queue is chunked, embedded with the *already-fitted*
   embedder, and appended to the *already-open* collection, so a new
   document becomes retrievable without restarting the process or
   rebuilding the whole index.

## Architecture

```mermaid
flowchart TD
    subgraph Client
        Q["POST /query<br/>{question, n_results}"]
        I["POST /ingest<br/>{doc_id, title, source, text}"]
        P["POST /ingest/process"]
        S["GET /stats · GET /health"]
    end

    subgraph API["Flask API (app.py) — rate limiting, size limits,<br/>structured logging (same hardening as M25)"]
        QE[/query endpoint/]
        IE[/ingest endpoint/]
        PE[/ingest-process endpoint/]
    end

    subgraph Pipeline["CapstoneRagPipeline"]
        Cache[("SqliteCache (M24)<br/>caches the GUARDED answer")]
        Guard["GuardrailedRagPipeline (M29)<br/>3 checks: retrieval confidence,<br/>vocab overlap, groundedness"]
        Rag["RagPipeline (M19)<br/>retrieve + extractive generate"]
        Store[("ChromaLikeClient /<br/>Collection (M17)")]
        Embed["SentenceEmbedder (M18/08)<br/>fit once at cold start"]
    end

    subgraph Ingest["Async ingestion"]
        SQS[("SQS emulator (M26)<br/>real HTTP server thread<br/>+ visibility timeout + DLQ")]
        Chunk["chunk_by_sentences (M16)"]
    end

    Q --> QE --> Cache
    Cache -- hit --> QE
    Cache -- miss --> Guard --> Rag --> Store
    Rag -.uses.-> Embed
    Guard -- result --> Cache

    I --> IE --> SQS
    P --> PE -->|"drain queue"| SQS
    SQS --> Chunk --> Embed
    Chunk -->|"new chunks"| Store
    PE -->|"invalidate"| Cache

    S --> API
```

### Why these choices (and not others)

- **Sentence-aware chunking, not fixed-size.** Milestone 28's deep-dive
  directly compared both strategies on this corpus's real retrieval
  quality and found sentence-aware chunking never splits a unit of
  meaning across chunk boundaries — the index this capstone builds at
  cold start (via Milestone 17's own `index_pipeline.build_chunks`)
  already uses it, and this project inherits that choice rather than
  re-litigating it.
- **The Chroma-like store (M17), not the FAISS-shaped `VectorIndex` (M9).**
  Milestone 28's benchmark is the record of that trade-off (recall vs.
  memory vs. indexing speed); this capstone picks the one Milestones
  19-29 already built on, for a single, consistent on-disk story
  (SQLite-backed, persistent across restarts if given a real `db_path`).
- **Extractive generation (M18), not a hosted LLM API.** No network
  access to a real LLM API exists in this sandbox (documented identically
  by every prior Phase 2 project); the extractive generator is a fully
  real, tested generation strategy, not a stub, and every guardrail and
  cache behavior proven here is about the *system*, not about which
  generation backend sits inside it.
- **One hardened engine, not two.** Milestone 25's own API exposes both
  the imperative `RagPipeline` and the LCEL `LangChainRagApp` so a caller
  can compare them. This capstone is a *deployment*, not a comparison —
  it serves the one, already-chosen-best engine (guardrailed + cached),
  the same way a real production service doesn't make every caller pick
  an engine on every request.

## Known limitations (stated honestly, not hidden)

This project found one genuine, reproducible interaction bug between
async ingestion (M26) and the guardrails (M29), and chose to document it
rather than paper over it:

**The embedder's TF-IDF vocabulary is fit once, at cold start, on the
original corpus.** `process_ingestion_queue()` correctly chunks and adds
a newly ingested document to the live vector index — but it does **not**
re-fit the embedder. A question that reuses vocabulary already in the
corpus (e.g. "overfitting", "model", "training") retrieves and answers
from a newly ingested document just fine. A question whose relevant
vocabulary is *entirely novel* to the new document can still be refused
by the vocabulary-overlap guardrail, even though the chunk is sitting
right there in the index — because `TfidfVectorizer.transform` silently
drops any word it never saw during `fit()`.

This was proven, not assumed: `scripts/run_capstone_eval.py` ingests two
real documents, one whose content overlaps existing vocabulary (works:
see `ingestion_demo.overlapping_vocabulary_case.worked_as_expected` in
`reports/capstone_eval_report.json`) and one that is fully novel jargon
(reproduces the limitation: see
`ingestion_demo.fully_novel_vocabulary_case.known_limitation_reproduced`).
Both are `true` in the committed report. `tests/test_capstone_pipeline.py`
asserts both outcomes directly, so a future change that silently "fixes"
this without updating this README will fail loudly instead of passing
quietly.

**What a production system would do instead:** periodically re-fit the
embedder on the full corpus (original + all ingested documents so far)
and hot-swap it into the pipeline, or — the more durable fix — replace
the from-scratch TF-IDF+SVD embedder with a true dense sentence embedding
model that doesn't have a closed vocabulary at all (the free/local
equivalent of `sentence-transformers`, unavailable in this sandbox for
the same no-network-access reason documented by every prior Phase 2
milestone). Both are explicitly out of scope for *this* milestone (which
combines Milestones 16-29 as they exist), and are noted here as the real
next step rather than silently left unsaid.

**Docker/Compose files are provided but not daemon-verified in this
sandbox.** `docker --version` succeeds here but `docker pull`/`docker
build` fail (`connect: no such file or directory` — no reachable Docker
daemon). The `Dockerfile`/`docker-compose.yml` are written to be correct
for a machine with a real Docker daemon; the actually-verified "deployable
locally" path in this sandbox is running the Flask dev server directly
with `python3` (below), exactly as honestly labeled in the files
themselves.

## Real test & eval results

```
$ python3 -m pytest tests/ -v
...
27 passed in 2.70s
```

```
$ python3 scripts/run_capstone_eval.py
Queries evaluated: 31
Cold pass: answer_precision=0.941 answer_recall=1.000 refuse_precision=1.000 refuse_recall=0.933
Cold avg latency: 0.802ms/query (31 real ask() calls)
Warm avg latency: 0.009ms/query (0 additional real ask() calls -- should be 0)
Speedup factor (avg latency): 91.07x
Refusal verdicts stable cold->warm: True

Ingestion (overlapping vocab) worked as expected: True
Ingestion (novel vocab) known limitation reproduced: True
```

The precision/recall numbers exactly match Milestone 29's own reported
single false-answer case (the "What is the weather like in Tokyo today?"
embedding-geometry false positive its README documents in detail) — this
is the intended, verified regression check: wrapping the guardrailed
pipeline in a cache must not change a single guardrail verdict, and it
doesn't. The ~91x warm-pass speedup and "0 additional real ask() calls"
are the real, measured proof that Milestone 24's caching goal
("a true repeat is genuinely free the second time") holds all the way
through the guardrail layer, not just the raw pipeline.

Full machine-readable numbers: `reports/capstone_eval_report.json`.

## How to run it

### Directly with Python (the verified path in this sandbox)

```bash
cd projects/19-phase2-rag-capstone
python3 -m pytest tests/ -v              # 27/27 passing
python3 scripts/run_demo.py              # short human-readable walkthrough
python3 scripts/run_capstone_eval.py     # full eval, writes reports/capstone_eval_report.json
python3 src/app.py                       # starts the API on :8003
```

With the API running, from another terminal:

```bash
curl -s localhost:8003/health
curl -s -X POST localhost:8003/query \
  -H 'Content-Type: application/json' \
  -d '{"question": "What is overfitting?"}'
curl -s -X POST localhost:8003/ingest \
  -H 'Content-Type: application/json' \
  -d '{"doc_id":"x1","title":"My Doc","source":"curl","text":"..."}'
curl -s -X POST localhost:8003/ingest/process
curl -s localhost:8003/stats
```

### With Docker (written, not daemon-verified here — see "Known limitations")

```bash
# from the repo root
docker compose -f projects/19-phase2-rag-capstone/docker-compose.yml up --build
```

## Implementation guide: key design decisions and trade-offs

- **Composition over reimplementation.** `capstone_access.py` is the one
  file that knows the real on-disk layout of every dependency project —
  every other module imports *through* it, following the exact
  `sys.path`-insert convention Milestones 17 onward already established
  (flat module names for plain `src/` directories; dotted-path import for
  the two real Python packages this repo has, Milestone 26's `src`
  package and Milestone 01's `service` package). No prior milestone's
  code was copied or edited to build this project.
- **A real local HTTP server for the SQS emulator, not a same-process
  fake.** `CapstoneRagPipeline.build_default()` starts a genuine
  `werkzeug` server thread serving Milestone 26's emulator and points a
  real `SqsClient` at it (the exact pattern Milestone 26's own
  `tests/test_sqs_client.py` uses to test against a real socket). This
  means `/ingest` really is an asynchronous, queue-mediated operation —
  a crashed consumer mid-ingest would leave the message safely
  redeliverable, not silently lost, because that's what the underlying
  queue actually does, not what a mock says it would do.
- **Cache invalidation on ingest is a full clear, not selective.** A more
  surgical cache would only invalidate entries whose retrieval could
  plausibly change. That's real extra complexity (tracking which cached
  questions' top-k results overlap which document) for a small corpus
  where a full clear costs nothing measurable; the simple, correct choice
  was taken deliberately, and is called out here rather than silently
  assumed to be free at a larger scale.
- **The DLQ is wired with `MaxReceiveCount=3` for the main ingestion
  queue.** Short enough that a genuinely malformed document doesn't
  consume many redelivery cycles before it's moved aside for a human to
  look at (`GET /ingest/process`'s response surfaces
  `dead_lettered_message_ids` directly), long enough that a message that
  failed once due to a transient issue gets a couple of real retries
  first.
- **Request/response shapes deliberately mirror Milestone 25's API**
  (`/health`, structured JSON logs, `X-Request-ID`, rate-limit headers,
  413/422/429 handling) so anyone who has read that project's README
  already knows how to read this one — consistency across the portfolio
  was treated as a real design value, not an afterthought.

## Interview prep

**Q1: Walk me through what happens, end to end, when a client calls
`POST /query`.**
> The request first clears two hardening layers inherited straight from
> our Milestone 25 API — rate limiting and a body-size ceiling — then
> Pydantic validates the question. From there it hits our query cache
> keyed on the normalized question text and `n_results`; a hit returns
> immediately, guardrail report and all, without touching retrieval or
> generation again. A miss runs retrieval against our Chroma-like vector
> store, extractive generation over the retrieved chunks, and then three
> independent guardrail checks — retrieval confidence, vocabulary
> overlap, and post-generation groundedness. Only if all three pass does
> the real answer go back; otherwise we return a fixed, honest refusal.
> Either way, the full guardrail report gets cached too, so a repeated
> refusal is also instant the second time.

**Q2: Why cache the guarded answer instead of just the raw RAG answer?**
> Because the expensive part of a request that's going to get refused
> anyway is still real work — a repeated out-of-domain question would
> otherwise re-run retrieval, generation, and all three guardrail checks
> every single time, for an answer we already know is "no." Caching the
> guarded result means a flood of the same bad question — which is a
> realistic abuse pattern — costs us one real computation, not N.

**Q3: What's the actual failure mode if your async ingestion queue's
consumer crashes halfway through processing a batch of documents?**
> Nothing is lost, by design, not by luck. SQS-style at-least-once
> delivery means a message we received but didn't explicitly delete stays
> invisible only for the visibility timeout, then becomes available again
> for the next consumer pass. I proved this directly in tests against a
> real HTTP server, not a mock — a deliberately malformed document gets
> redelivered up to `MaxReceiveCount` times and then lands in a real dead
> letter queue, with its ID surfaced in the `/ingest/process` response, so
> an operator can see exactly what's stuck instead of it silently
> vanishing.

**Q4: You found a limitation where newly ingested documents with novel
vocabulary get refused. Why didn't you just fix it before shipping?**
> Because the honest fix — re-fitting or replacing the embedder — is a
> different, larger piece of work than this milestone's actual scope
> (combining what Milestones 16 through 29 already built), and because
> shipping a silent, undocumented gap is worse than shipping a documented
> one. I wrote a test that locks in the exact behavior today, reproduced
> it with a real ingested document in the eval script, and wrote up
> concretely what a production fix would look like — periodic re-fit and
> hot-swap, or moving to an embedder without a closed vocabulary. That's
> the trade-off I'd actually explain to a team lead: here's what works,
> here's the one case it doesn't, here's why, and here's the fix if we
> need it before this gets more ingestion traffic.

**Q5: How did you verify that adding a cache layer didn't change your
guardrails' actual behavior?**
> I re-ran Milestone 29's own 31-question labeled eval set — the same
> real in-domain/out-of-domain questions, unchanged — through the
> combined capstone pipeline twice: a cold pass and a warm, fully-cached
> pass. The precision/recall numbers matched Milestone 29's standalone
> results exactly, and I asserted programmatically that every single
> refusal verdict was identical between the two passes. That's the actual
> regression check, not an assumption that caching is "transparent."

**Q6: Why extractive generation instead of calling a real LLM API?**
> No network access to a hosted LLM API exists in this environment — that
> was checked directly (not assumed) and documented identically across
> every Phase 2 project in this portfolio. The extractive generator is a
> fully real generation strategy with its own tests and limitations (it
> can only ever return sentences that are literally present in retrieved
> context, which is actually a nice property for something like a
> groundedness guardrail), and everything I built and measured in this
> capstone — caching, guardrails, async ingestion — is about the system
> around generation, which would work exactly the same way with a real
> LLM swapped in behind `ExtractiveAnswerGenerator`'s interface.

## Hands-on assignment for you (beginner-friendly, ~25-35 min)

1. Run `python3 scripts/run_demo.py` yourself and read the printed
   output top to bottom — in your own words, explain what changed about
   the "Dropout Regularization" question's sources list before vs. after
   ingestion.
2. Open `reports/capstone_eval_report.json` and find
   `guardrail_eval.cold_pass.false_answer` (should be `1`) and the
   matching entry in `per_query`. Which question was it, and which
   guardrail check do you think *should* have caught it but didn't?
   (Hint: re-read this project's "Known limitations" and Milestone 29's
   own README section on embedding-geometry noise.)
3. In `src/capstone_pipeline.py`, read `process_ingestion_queue()`'s
   docstring on the known vocabulary limitation. Try ingesting a document
   of your own (via `pipeline.ingest_document(...)` in a Python shell, or
   `POST /ingest` against the running API) using only words that are
   *not* in the original 5-document corpus, process the queue, then ask a
   question about it. Did it get refused? Does that match what the
   README predicted?

Report back in chat what you found for #2 and #3 — that's what gets
logged in `LEARNING_VERIFICATION.md` as actually verified by you.
