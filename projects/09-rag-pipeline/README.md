# Milestone 19 — Full RAG Pipeline (retrieval + generation, end to end)

## What this is, in plain language

Earlier milestones built the two halves of a Retrieval-Augmented Generation
(RAG) system separately:

- **Milestone 17** built a real, persistent vector database (modeled on
  Chroma's actual API) that can find the most relevant chunks of text for a
  question.
- **Milestone 18** built a real answer generator that takes those retrieved
  chunks and turns them into a cited, grounded answer.

This milestone wires those two pieces into **one object you can actually
call** — `RagPipeline` — and puts a small, real web API in front of it, so
"ask a question, get a grounded answer with sources" is one HTTP request
away instead of something you'd have to assemble by hand from three or four
different modules every time.

Concretely: you send a question like *"What is overfitting?"* to
`POST /query`, and you get back a real answer extracted from the actual
indexed documents, plus exactly which document(s) it came from — never a
free-generated answer that might be making something up.

## Why a new project instead of editing Milestone 18's files

Milestone 18 already had a small two-function module
(`projects/08-local-llm-generation/src/rag_pipeline.py`) that wired
retrieval and generation together — but its own docstring says plainly that
it's a stopgap built so Milestone 18 could evaluate generation quality, not
the "dedicated end-to-end project" the roadmap calls for at Milestone 19.
This project is that dedicated project:

- A stateful `RagPipeline` class (build the index once, then call `.ask()`
  as many times as you want) instead of passing `collection`/`embedder`/
  `generator` into a function on every call.
- A real, tested **Flask API** (`/health`, `/query`) — the "API-shaped entry
  point" promised in this repo's progress log — instead of only a Python
  function you'd have to import yourself.
- A deliberately **scoped-down** API: no rate limiting, no structured
  logging, no payload-size limits here. Milestone 3's classical-ML API
  already has all three (from Milestones 12 and 14), and Milestone 25 ("RAG
  API service") is explicitly where this API gets that same production
  hardening. Keeping it out of Milestone 19 keeps this milestone focused on
  one thing: is the *pipeline itself* correct, end to end?

## Architecture

```mermaid
flowchart LR
    subgraph "Build time (RagPipeline.build_default)"
        A["Milestone 16\nbuilt-in 5-doc corpus"] --> B["Milestone 16\nsentence-aware chunker"]
        B --> C["Milestone 8\nSentenceEmbedder.fit()"]
        C --> D["Milestone 17\nChromaLikeClient\n(SQLite-backed)"]
    end

    subgraph "Query time (RagPipeline.ask)"
        Q["Question"] --> E["embedder.encode()"]
        E --> F["Collection.query()\ncosine-distance search"]
        D -.populated once.-> F
        F --> G["top-k context chunks\n(text, title, doc_id, distance)"]
        G --> H["Milestone 18\nExtractiveAnswerGenerator"]
        H --> I["RagAnswer\n(answer, sources,\nsupporting_sentences, grounded)"]
    end

    subgraph "API layer (src/app.py)"
        J["POST /query\n{question, n_results}"] -- Pydantic validation --> K["RagPipeline.ask()"]
        K --> L["JSON response"]
        M["GET /health"] --> N["RagPipeline.is_ready"]
    end

    I -.wrapped by.-> K
```

## Implementation guide

### Running it

From this project's root (`projects/09-rag-pipeline/`):

```bash
# Run the full demo: builds the index, evaluates all 16 known
# query/answer pairs end to end, exercises the real Flask API, and writes
# reports/rag_pipeline_report.json
python3 scripts/run_rag_pipeline_demo.py

# Run the API itself locally (manual, not part of the automated test suite)
python3 src/app.py
# then, in another terminal:
curl -X POST http://127.0.0.1:8001/query \
  -H "Content-Type: application/json" \
  -d '{"question": "What is overfitting?"}'
```

### Running the tests

```bash
python3 -m pytest tests/ -v
```

`tests/test_pipeline.py` tests `RagPipeline` itself with the real corpus,
embedder, and vector store (nothing mocked). `tests/test_app.py` tests the
Flask API through Flask's own `test_client()` — real HTTP-shaped
request/response cycles through real routing and real Pydantic validation,
sharing one pipeline across the whole file (built once, in a
module-scoped fixture) since rebuilding the index per test would be slow
for no real benefit to what's being tested at the API layer.

### Key design decisions and trade-offs

1. **One stateful object, not a function per call.** `RagPipeline.ask()`
   is the only method most callers need; `retrieve()` is exposed separately
   because tests and the demo script both want to inspect exactly what was
   retrieved, not just the final answer.
2. **In-memory SQLite by default, real file on disk for the demo.**
   `RagPipeline.build_default(db_path=":memory:")` is the default because
   it's what every test uses — fast, and automatically cleaned up. The demo
   script explicitly passes a real file path (`reports/rag_pipeline_store.sqlite3`),
   matching Milestone 17's own convention of committing its index file.
3. **Flask + Pydantic, not FastAPI.** This environment's network access
   doesn't reach PyPI, so FastAPI can't be installed; Flask and Pydantic
   are already installed. This is the same substitution Milestone 3's API
   made, for the same reason, documented there in detail.
4. **No hallucination risk, by construction.** Because generation is
   extractive (Milestone 18's design), every sentence in an answer is a
   verbatim substring of a retrieved chunk — `test_ask_returns_a_grounded_rag_answer`
   asserts this directly at the full-pipeline level, not just inside the
   generator's own unit tests.
5. **Deliberately thin API.** Rate limiting, structured logging, and
   request-size limits are left to Milestone 25 on purpose (see "Why a new
   project" above) — this keeps the Milestone 19 deliverable about pipeline
   correctness, not duplicating hardening work Milestone 3 already did for
   a different service.

### Real measured results

Running `scripts/run_rag_pipeline_demo.py` against Milestone 17's real
16-question hand-labeled eval set, through the *full* pipeline (retrieval
**and** generation, not retrieval alone):

```
grounded_in_relevant_doc_rate = 1.0000 (16/16)
```

Every one of the 16 real questions produced an answer grounded in a chunk
from a document that was independently hand-labeled as actually relevant to
that question — consistent with (not suspiciously better than) Milestone
17's own retrieval-only finding of `recall@3 = 1.0` on the same query set,
which is exactly what you'd expect: this milestone didn't change retrieval
quality, it wired an already-good retriever to an already-grounded
generator and verified the two still agree once combined.

Full test suite:

```
$ python3 -m pytest tests/ -v
23 passed in 1.23s
```

Repo-wide (`bash scripts/check.sh -v`, all 9 projects, 328 tests total):

```
01-classical-ml-pipeline: tests          105 passed
02-embeddings-semantic-search: tests      12 passed
03-semantic-search-engine: tests          21 passed
04-aws-s3-storage-workflow: tests         47 passed
05-gcp-storage-workflow: tests            55 passed
06-document-ingestion-chunking: tests     35 passed
07-vector-db-chunks: tests                50 passed
08-local-llm-generation: tests            33 passed
09-rag-pipeline: tests                    23 passed
repo: secret scan                         clean
ci_check: all checks passed.
```

## Interview prep

**Q: Walk me through what happens when a question hits your `/query`
endpoint.**
A: The Flask route validates the request body with a Pydantic model first —
that rejects a missing, blank, or oversized question, or an out-of-range
`n_results`, before any real work happens. Once validated, I call
`RagPipeline.ask()`, which embeds the question with the same fitted
embedder used to build the index, queries a SQLite-backed vector store for
the top-k nearest chunks by cosine distance, and passes those chunks to an
extractive generator that scores every sentence in them against the
question and returns the best-matching ones verbatim, with a citation. The
route serializes that into JSON. Nothing in that path can hallucinate text
that isn't actually in the indexed documents, because the generator never
free-generates — it only extracts.

**Q: Why extractive generation instead of a real LLM?**
A: Practically, I didn't have network access to install `transformers` or
call a hosted model in this environment, so I had an honest choice: ship a
from-scratch n-gram language model's free-generated output as the "RAG
answer," or be upfront that it isn't coherent enough at this corpus size to
answer questions reliably, and use a retrieval-grounded extractive approach
instead. I went with the latter and documented why. It's also a legitimate
production pattern on its own — plenty of real systems favor extractive or
lightly-templated synthesis specifically because it can't hallucinate,
which is a real trade-off against a generative model's ability to
paraphrase and synthesize across sentences.

**Q: How did you verify the pipeline actually works end to end, not just
each piece in isolation?**
A: Two things. First, `tests/test_pipeline.py` has an integration test that
takes a sample of Milestone 17's independently hand-labeled query/answer
pairs — not reverse-engineered from what the pipeline happens to retrieve —
and asserts the generated answer is grounded in a chunk from an actually
relevant document for at least 80% of them. Second, the demo script runs
all 16 of those real queries through the live pipeline and writes the real
per-query results to a JSON report, so the number in my README isn't
something I typed in by hand.

**Q: What would break first if this had to serve real traffic?**
A: The vector search itself — it's a brute-force cosine-distance scan over
every chunk, which is fine at this corpus's size (tens of chunks) but is
`O(n)` per query and wouldn't scale to a real corpus of millions of chunks
without an approximate nearest-neighbor index (what Chroma's real HNSW
index or FAISS exist to provide). Separately, the API itself has none of
the production hardening Milestone 3's classical-ML API has — no rate
limiting, no structured request logging — because I scoped that
deliberately to a later milestone (25) rather than pretending this is a
production-ready service today.

**Q: How is request validation handled, and why does it matter here
specifically?**
A: Pydantic validates the question length, blankness, and the `n_results`
range before the pipeline ever runs. It matters here specifically because
the extractive generator's cost scales with how much text it has to score
sentence by sentence against the question — an unbounded question length,
or an `n_results` far outside what the corpus can usefully support, is a
real (if small-scale) resource-exhaustion surface for a public endpoint,
not just a style nitpick.

**Q: If I asked you to add a second, real generative backend later, what
would change?**
A: Very little in this pipeline. Milestone 18 already defined an
`LLMClient` interface specifically so a concrete generation backend is
swappable; I'd write one new class satisfying that interface (e.g. wrapping
a real hosted or local transformer) and plug it into `RagPipeline` in place
of `ExtractiveAnswerGenerator`. The retrieval half, the Flask routes, and
the validation layer wouldn't need to change at all — that separation is
exactly the point of the interface.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. Open `reports/rag_pipeline_report.json` after running
   `python3 scripts/run_rag_pipeline_demo.py`. Pick any one query from
   `eval.per_query` and read its `answer_preview`. Does it actually read
   like a sensible answer to that specific question? Note any case where it
   feels like a stretch, even if `grounded_in_relevant_doc` is `true`.
2. In `src/schemas.py`, `MAX_QUESTION_LENGTH` is 2000 characters. Try
   lowering it to something tiny (like 10) in a scratch copy, re-run
   `tests/test_app.py`, and explain in your own words which specific test
   you'd expect to start failing and why.
3. `RagPipeline.ask()` on a totally unrelated question (see
   `test_ask_on_irrelevant_question_is_not_falsely_grounded`) is expected
   to come back ungrounded or without supporting sentences. Try asking the
   live API (`python3 src/app.py`, then `curl`) a question totally outside
   this corpus's topics (ML/overfitting/embeddings/RAG/chunking) and see
   what comes back. Does the response honestly reflect that nothing
   relevant was found, or does it look like it's making something up?

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
