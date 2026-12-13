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

## Hands-on assignment for Milestone 19 (beginner-friendly, ~20 min)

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

---

# Milestone 20 — RAG Evaluation Harness

## What this is, in plain language

Milestone 19 proved the RAG pipeline *works* — it retrieves, it generates,
it's grounded. But "works" and "is actually good, and will tell you loudly
the moment it stops being good" are different claims. Milestone 20 is a
small, reusable **evaluation harness** (`src/rag_eval_harness.py`) that
turns "is this RAG system any good" into a handful of concrete, repeatable
numbers instead of a vibe:

- **Retrieval quality** — did the vector search actually find the right
  documents? (This reuses Milestone 17's own `hit_rate@1`/`precision@k`/
  `recall@k`/MRR metrics unchanged — no need to reinvent that arithmetic a
  second time.)
- **Answer-grounding / citation quality** — new in this milestone. Of the
  documents the generated *answer* actually cited, how many were genuinely
  relevant (**citation precision**)? Of the documents that were genuinely
  relevant, how many did the answer's citations actually cover (**citation
  recall**)? And is every sentence in the answer actually, verbatim, present
  in the real retrieved text (**groundedness** — the no-hallucination
  check)?

Why keep retrieval and generation scored separately instead of one combined
number? Because they can fail independently, and a single blended score
would hide *which half* broke. A system can retrieve the right chunk but
cite it sloppily (good retrieval, mediocre citation precision); a system
could — in principle — retrieve badly and still sound confident. Reporting
both tells you where to look when a number drops.

## Architecture

```mermaid
flowchart TD
    subgraph "Milestone 17 eval set (reused, not re-labeled)"
        Q["16 hand-labeled queries\n+ relevant_doc_ids"]
    end

    subgraph "run_harness(pipeline, eval_queries)"
        Q --> P["RagPipeline.ask(question)\n(Milestone 19, one real call per query)"]
        P --> RA["RagAnswer\n(answer, sources, supporting_sentences,\ngrounded, context_chunks)"]
        RA --> R1["evaluate_retrieval()\n(Milestone 17's metrics, reused)"]
        RA --> R2["evaluate_answer()\n(new: citation precision/recall,\nverbatim-grounding check)"]
    end

    R1 --> AG1["aggregate_retrieval()\nhit_rate@1, precision@k,\nrecall@k, MRR"]
    R2 --> AG2["aggregate_answers()\nmean citation precision/recall,\ncitation_hit_rate, grounded_rate"]

    AG1 --> REPORT["RagHarnessReport\n(retrieval + answers, side by side)"]
    AG2 --> REPORT
    REPORT --> JSON["reports/rag_evaluation_report.json"]
```

## Implementation guide

### Running it

From this project's root (`projects/09-rag-pipeline/`):

```bash
python3 scripts/run_rag_evaluation.py
```

This builds a fresh in-memory `RagPipeline` (the same `build_default()` cold
start Milestone 19 uses), runs the harness against all 16 of Milestone 17's
real hand-labeled queries, prints a summary table plus every query's
citation precision/recall, and writes
`reports/rag_evaluation_report.json`.

### Running the tests

```bash
python3 -m pytest tests/test_rag_eval_harness.py -v
```

Two layers, same discipline as every other milestone in this repo:
synthetic, hand-constructed `RagAnswer`s where the correct precision/
recall/groundedness is known in advance (so the arithmetic itself is
proven correct), plus real end-to-end runs of `run_harness()` against the
actual `RagPipeline` built on the actual corpus (so the harness is proven
to actually work against the real system, not just against fixtures).

### Key design decisions and trade-offs

1. **Reuse Milestone 17's retrieval metrics unchanged, add only what's
   new.** `evaluate_query`/`aggregate` from
   `projects/07-vector-db-chunks/src/evaluation.py` are imported directly.
   Reimplementing precision@k/recall@k/MRR a second time under a new name
   would just create a second place for that arithmetic to silently drift.
2. **One real `ask()` call per query, not a separate retrieve-only call.**
   `run_harness()` scores both retrieval and answer-grounding from the
   *same* pipeline call, so the two metric families are always scored
   against the exact same real retrieval result — never a second query that
   could (even subtly) return something different.
3. **Citations are resolved from title back to `doc_id` deliberately
   without a defensive fallback.** `TITLE_TO_DOC_ID[title]` raises a loud
   `KeyError` on an unrecognized title rather than silently treating it as
   "not relevant" via `.get(title, title)`. A real built-in document's
   title should *always* resolve; if it doesn't, something upstream broke
   and a quiet, under-counted citation score would hide that.
4. **Groundedness is re-checked independently in the harness, not trusted
   from `RagAnswer.grounded` alone.** `evaluate_answer()` verifies every
   `supporting_sentence` is actually a verbatim substring of the real
   retrieved `context_chunks` text, in addition to checking the generator's
   own self-reported `grounded` flag — see
   `test_hallucinated_supporting_sentence_is_never_fully_grounded`, which
   proves a hand-crafted hallucination is caught even if the upstream flag
   were wrong.
5. **A small, generic module other RAG projects can depend on.** Per the
   roadmap's own note for this milestone, `rag_eval_harness.py` takes any
   `RagPipeline` and any list of `EvalQuery` objects — Milestone 21's
   planned LangChain rebuild or Milestone 23's multi-document RAG can reuse
   `run_harness()`/`evaluate_answer()` directly instead of writing a third
   copy of this scoring logic.

### Real measured results

Running `python3 scripts/run_rag_evaluation.py` against Milestone 17's real
16-question hand-labeled eval set:

```
=== Retrieval quality (Milestone 17's metrics, reused) ===
  hit_rate@1          = 0.9375
  mean precision@k    = 0.7917
  mean recall@k       = 1.0000
  mean reciprocal rank = 0.9688

=== Answer-grounding / citation quality (new, Milestone 20) ===
  mean citation precision = 0.7812
  mean citation recall    = 1.0000
  citation hit rate       = 1.0000
  grounded rate           = 1.0000
  non-empty answer rate   = 1.0000
```

Note that citation precision (0.7812) is honestly a bit lower than
retrieval precision@k (0.7917) — close, but not identical, because they're
genuinely different measurements: retrieval precision@k is computed per
*retrieved chunk*, while citation precision is computed per *distinct
document the answer actually cited* after the generator selected and
de-duplicated sources. The two numbers agreeing closely (not blindly
matching) is itself evidence the harness is measuring something real rather
than recomputing the same quantity under two names. Full per-query detail
(including the 7 queries where the generator cited one relevant and one
irrelevant source, dragging citation precision to 0.5 for those specific
questions) is in `reports/rag_evaluation_report.json`.

Full test suite:

```
$ python3 -m pytest tests/ -v
39 passed in 1.47s
```

Repo-wide (`bash scripts/check.sh -v`, all 9 projects):

```
01-classical-ml-pipeline: tests          105 passed
02-embeddings-semantic-search: tests      12 passed
03-semantic-search-engine: tests          21 passed
04-aws-s3-storage-workflow: tests         47 passed
05-gcp-storage-workflow: tests            55 passed
06-document-ingestion-chunking: tests     35 passed
07-vector-db-chunks: tests                50 passed
08-local-llm-generation: tests            33 passed
09-rag-pipeline: tests                    39 passed
repo: secret scan                         clean
ci_check: all checks passed.
```

## Interview prep (Milestone 20)

**Q: Why do you score retrieval and generation separately instead of one
overall "RAG quality" score?**
A: Because they fail independently, and a blended score hides which half
broke. If my retrieval is strong but my citation precision drops, that
tells me the generator is citing sloppily even though the right chunk was
available — a prompt/selection-logic problem, not an indexing problem. If I
only had one combined number, a regression in either place would look the
same from the outside and I'd waste time debugging the wrong component.

**Q: Walk me through citation precision versus citation recall, concretely.**
A: For a given question, citation precision asks "of the documents the
answer actually cited, how many were genuinely relevant" — it punishes
over-citing irrelevant sources. Citation recall asks "of the documents that
were genuinely relevant, how many did the answer's citations cover" — it
punishes under-citing, missing a document that actually mattered. A system
that cites every document in the corpus for every answer would get perfect
recall and terrible precision; a system that never cites anything gets zero
on both.

**Q: How do you make sure this harness itself isn't lying to you — i.e.
that a bug in the harness wouldn't just report fake good numbers?**
A: Two ways. First, the arithmetic has unit tests with hand-computed
expected answers — synthetic `RagAnswer` objects where I know, by
construction, exactly what the precision/recall/groundedness should be, so
a bug in the scoring logic itself would fail those tests even if the real
pipeline were perfect. Second, the harness independently re-verifies
groundedness by checking supporting sentences against real retrieved text,
rather than trusting the generator's own self-reported flag — so it can
catch a hallucination even if an upstream bug incorrectly marked an answer
as grounded.

**Q: What would you add to this harness if you had a real generative LLM
backend instead of extractive generation?**
A: The citation/grounding checks here lean on extractive generation's
guarantee that every sentence is a verbatim substring of retrieved text —
that check becomes meaningless for a generative model that paraphrases. I'd
add a semantic-overlap or entailment-style check (does the generated
sentence's *claim* appear to be supported by the retrieved text, not
literally present word-for-word) and keep the citation precision/recall
metrics as-is, since those only depend on which documents were cited, not
on how the sentence was phrased.

**Q: This harness only has 16 labeled queries. Is that actually enough?**
A: Honestly, no — not for a production quality bar, though it's enough to
catch a real regression during development, which is this milestone's
actual job. 16 hand-labeled queries over a 5-document corpus gives a rough
signal and already caught one real wiring bug during Milestone 18's
development (a citation-provenance bug). For a production system I'd want
a much larger, continuously-growing labeled set, ideally sourced from real
user queries and logged disagreements, not just the author's own guesses at
what questions a document answers.

## Hands-on assignment for Milestone 20 (beginner-friendly, ~20 min)

1. Run `python3 scripts/run_rag_evaluation.py` yourself and open
   `reports/rag_evaluation_report.json`. Find the query with the lowest
   `citation_precision` in `answers.per_query`. Look at its `cited_doc_ids`
   versus `relevant_doc_ids` — which extra, irrelevant document got cited,
   and can you guess why (hint: look at that query's wording versus the
   extra document's topic)?
2. Open `tests/test_rag_eval_harness.py`'s
   `test_hallucinated_supporting_sentence_is_never_fully_grounded` test. In
   your own words, explain why the harness re-checks groundedness itself
   instead of just trusting `RagAnswer.grounded`. What real bug could that
   independent check catch that trusting the flag alone would miss?
3. Try changing one of Milestone 17's `EVAL_QUERIES` entries' wording (in a
   scratch copy, not committed) to something more ambiguous that could
   plausibly match two documents, pass it to `run_harness()` as a one-item
   `eval_queries` list, and see how `citation_precision` and
   `citation_recall` respond differently to that ambiguity.

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
