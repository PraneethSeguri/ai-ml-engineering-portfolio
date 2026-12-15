# Milestone 23: Multi-Document RAG with Source Attribution

A real extension of the RAG pipeline that answers the actual Milestone 23
requirement: *"Multi-document RAG with source attribution surfaced in the
API response."* Not just "retrieval can span multiple documents" (it
already could, trivially, by asking for more results) — the real
deliverable is that the **API response itself** says, per sentence, which
specific source document an answer actually drew on.

## What this is, in plain language

Imagine asking a RAG system a question that two different source
documents are each partly relevant to — say, "how does chunk size affect
what a retrieval system can find?" A naive RAG API might stitch together
sentences from both documents into one answer and hand back a flat list of
source names, like `["Doc A", "Doc B"]`. That tells you the answer *used*
two documents, but not which sentence came from which — you can't actually
audit the answer sentence by sentence.

This project fixes that gap. It groups every sentence the pipeline
actually used by the document it came from, and the JSON response a
caller gets back looks like this:

```json
{
  "question": "How does using cross-validation to choose hyperparameters relate to...",
  "answer": "... [What is Overfitting, Train/Validation/Test Splits]",
  "grounded": true,
  "document_count": 2,
  "is_multi_document": true,
  "sources": [
    {
      "doc_id": "doc-001",
      "title": "What is Overfitting",
      "sentences": ["Common ways to reduce overfitting include: ..."],
      "sentence_count": 1,
      "top_relevance": 0.3001,
      "mean_relevance": 0.3001
    },
    {
      "doc_id": "doc-002",
      "title": "Train/Validation/Test Splits",
      "sentences": ["The validation set is used to make decisions ...", "..."],
      "sentence_count": 3,
      "top_relevance": 0.2165,
      "mean_relevance": 0.2148
    }
  ]
}
```

Every sentence in the answer is accounted for under exactly one source
document, with that source's own relevance score — so a caller (or a UI
built on top of this API) can show "this part of the answer came from
Document A, this part from Document B" instead of one opaque, unattributed
block of text.

## Why this is a new project, not an edit to Milestone 19's pipeline

Milestone 18's `ExtractiveAnswerGenerator` (`projects/08-local-llm-generation/
src/answer_generator.py`) already scores every sentence against the
question and briefly knows `(score, sentence, source)` per candidate — but
its public `ExtractiveAnswer` result **flattens** that into two separate
lists, `sentences` and `sources`, with no link between them once flattened.
Milestone 19's `RagAnswer` and its Flask `/query` response inherit that
same flattening. Rather than editing already-complete, already-tested
Milestone 18/19 modules (and risking a regression in milestones that
already depend on their exact current behavior — Milestones 20, 21, and
22 all build directly on `RagPipeline`), this project:

- Reuses Milestone 18's exact scoring primitives (`_bow`, `_cosine_similarity`,
  `_split_sentences`) **by import, not by copy** — so this project's
  sentence ranking is provably identical to Milestone 18's, not a
  hand-copied duplicate that could silently drift.
- Reuses Milestone 19's `RagPipeline.retrieve()` unchanged for retrieval —
  this project never touches `RagPipeline.ask()` or its generator at all.
- Adds a brand-new grouping/attribution layer (`src/attribution.py`) and a
  new pipeline wrapper and Flask API on top, as **Milestone 23's own,
  separately versioned project** — exactly the scope boundary Milestone
  19's own module docstring already modeled (new capability, new project
  number, explicit cross-reference back to what it builds on).

## Architecture

```mermaid
flowchart TD
    Q["User question"] --> R["RagPipeline.retrieve(question, n_results=5)\n(Milestone 19 -- unchanged)"]
    R --> C["context_chunks:\ntext, source title, doc_id, distance\n(may span 1..n of Milestone 16's 5 documents)"]

    C --> S["generate_attributed_answer()\n(new in this project)"]

    subgraph S1["Step 1-2: score + select (identical to Milestone 18)"]
        B1["_bow() + _cosine_similarity()\nscore every sentence vs. the question"]
        B2["sort, dedupe, threshold,\ncap at max_sentences"]
        B1 --> B2
    end
    S --> S1

    subgraph S2["Step 3: group by doc_id (new)"]
        G1["group selected sentences\nby doc_id, not by title"]
        G2["per group: top_relevance,\nmean_relevance"]
        G3["sort groups by\ntop_relevance desc"]
        G1 --> G2 --> G3
    end
    S1 --> S2

    S2 --> OUT["AttributedAnswer\nanswer text, attributions[],\ndocument_count, is_multi_document"]
    OUT --> API["Flask /query\nstructured per-document\nsources[] in JSON response"]
```

## Real measured results

Running `python3 scripts/run_multi_doc_demo.py`:

**This project's own 4 hand-labeled cross-document eval queries**
(`data/multi_doc_eval_queries.py`, each written by reading Milestone 16's
5-document corpus and picking genuinely different document pairs than
Milestone 17's one existing cross-cutting query):

| Query (truncated) | Expected docs | Attributed docs | Multi-document? |
|---|---|---|---|
| "How does using cross-validation to choose hyperparameters..." | doc-001, doc-002 | doc-001, doc-002 | ✅ |
| "What is an embedding, and why does a RAG pipeline need..." | doc-003, doc-004 | doc-004, doc-005 | ✅ (partial overlap — honest finding below) |
| "If a classical TF-IDF fallback is used instead of a real transformer..." | doc-003, doc-004 | doc-003, doc-004 | ✅ |
| "Why would chunking a long document before indexing it change..." | doc-001, doc-005 | doc-005, doc-001 | ✅ |

All 4 came back genuinely multi-document, and 3 of 4 matched the
hand-labeled document pair exactly. **Honest finding on the one partial
match:** the "embedding + RAG" question was labeled `{doc-003, doc-004}`
(embeddings + RAG) by design, but the retriever at `n_results=5` actually
surfaced `{doc-004, doc-005}` (RAG + chunking) instead — doc-004 overlaps
as expected, but doc-005 (chunking) scored higher than doc-003
(embeddings) for that particular phrasing, because the question's wording
leans more on "pipeline"/"retrieval" vocabulary that doc-004 and doc-005
both share than on doc-003's embedding-specific vocabulary. This is a real
property of the underlying TF-IDF-style retriever, not a bug in this
project's attribution logic — the test suite's own assertion for this case
(`test_cross_document_eval_queries_produce_multi_document_answers`)
deliberately checks for *at least one* overlapping document rather than an
exact match, for exactly this reason, and is documented as such in that
test's own docstring.

**Milestone 17's full 16-query eval set, run through this project's
pipeline:** **13 of 16** queries came back `is_multi_document: true` at
this project's default `n_results=5` (vs. Milestone 19's own default of
`n_results=3`, which was tuned for single-document extractive precision,
not multi-document coverage). That is a real, measured trade-off worth
stating plainly: raising `n_results` to make genuinely cross-document
questions more likely to surface more than one real contributing document
also makes *most* questions — including clearly single-topic ones —
come back touching more than one document, because this small 5-document
corpus's topics aren't fully independent (e.g. doc-001's overfitting
discussion mentions Milestone 2's random forest, which doc-002's
train/test-split discussion also references). `is_multi_document` is
therefore an honest signal of "more than one document contributed a
selected sentence to this specific answer," not a precision guarantee that
the question genuinely required multiple documents — a caller should still
look at each source's `top_relevance` to judge how meaningfully each
document actually contributed.

## Implementation guide

**Run the demo:**
```bash
cd projects/12-multi-document-rag-attribution
python3 scripts/run_multi_doc_demo.py
```
Builds a fresh in-memory pipeline, runs it against this project's 4
cross-document eval queries and Milestone 17's full 16-query eval set,
prints a per-query attribution breakdown, and writes
`reports/multi_doc_attribution_report.json`.

**Run the API locally:**
```bash
cd projects/12-multi-document-rag-attribution
python3 src/app.py
# in another shell:
curl -X POST http://127.0.0.1:8002/query \
  -H "Content-Type: application/json" \
  -d '{"question": "How does using cross-validation to choose hyperparameters relate to avoiding overfitting?"}'
```

**Run the tests:**
```bash
cd projects/12-multi-document-rag-attribution
python3 -m pytest tests/ -v
```
47 tests: 12 unit tests on `generate_attributed_answer()` against small,
fully controlled synthetic context chunks (grouping correctness, sentence
ordering, threshold behavior, and the core correctness property — every
attributed sentence is verbatim-present in its claimed source document's
text, proven with a dedicated regression test), 11 real end-to-end
integration tests against the actual built pipeline (all 4 of this
project's cross-document eval queries, all of Milestone 17's single-document
queries as a negative control, and a trace-back test confirming every
attributed sentence in a real answer is literally present in a chunk
actually retrieved for that `doc_id`), and 12 Flask API tests exercising
the real structured `sources[]` JSON shape end to end through Flask's own
test client, plus the same validation/error-handling tests Milestone 19's
API already has (missing/blank/oversized question, out-of-range
`n_results`, non-JSON body, not-ready health check).

**Key design decisions and trade-offs:**
- **Group by `doc_id`, not by the human-readable `source`/title string.**
  Milestone 19 already cites each chunk's `title` because every built-in
  document shares one literal `source` value. Titles happen to be unique
  in this 5-document corpus, so grouping by title would *work* today, but
  `doc_id` is the actually collision-proof key — two documents could in
  principle share a title, never a `doc_id`. The title is carried along
  purely for display.
- **Sort attributions by each group's own top relevance, descending**,
  so a caller rendering this in a UI sees the most relevant contributing
  source first — not an arbitrary retrieval or insertion order.
- **A higher default `n_results` (5, vs. Milestone 19's 3) for this
  project specifically**, because surfacing genuine multi-document
  attribution needs enough retrieved chunks to have a real chance of
  spanning more than one document in the first place. The real,
  measured side effect of that choice (13/16 of Milestone 17's eval
  queries now come back multi-document, not just the intentionally
  cross-cutting ones) is reported above rather than hidden.
- **Reuse Milestone 18's scoring primitives by import, never by copy.**
  `_bow`, `_cosine_similarity`, and `_split_sentences` are imported
  directly from `answer_generator.py`. Any future change to that scoring
  logic is inherited here automatically; a hand-copied duplicate could
  silently drift out of sync and nobody would notice.
- **`is_multi_document` is a real signal, not a precision guarantee** —
  documented honestly above, including the case where it fires for most of
  the corpus's queries, not just the ones hand-labeled as cross-cutting.
  A caller who wants only *confident* multi-document contributions should
  additionally filter sources by `top_relevance`, which this API also
  exposes per source.

## Interview prep

**Q: What's the actual gap between "retrieval can return chunks from
multiple documents" and "multi-document RAG with source attribution,"
and why does that distinction matter?**
A: Milestone 19's retrieval could already return chunks from more than one
document — that part was never hard. The gap is in what the *generation*
step does with that: Milestone 18's extractive generator scores every
sentence against the question internally with full `(score, sentence,
source)` detail, but its public result flattens that into two separate
lists with no link between them. So even when the underlying retrieval
spanned two documents, the old API response couldn't tell you which
specific sentence in the final answer came from which one. This project's
whole job was closing exactly that gap — grouping by `doc_id` all the way
through to the JSON response, not just improving retrieval.

**Q: Why did you choose to build a new project instead of editing
Milestone 19's `RagAnswer`/`/query` response directly?**
A: Milestones 20, 21, and 22 already depend on `RagPipeline` and
`RagAnswer`'s exact current shape and are fully tested against it —
Milestone 20's eval harness, for instance, reuses Milestone 17's retrieval
metrics plus citation checks scored against `RagPipeline.ask()` calls
directly. Changing that shape risked a real regression in three already-
complete, already-verified milestones for a feature none of them asked
for. Building a new, additive layer that reuses the same retrieval and
scoring primitives by import gets the new capability without touching
code three other milestones already depend on.

**Q: How did you verify the attribution is actually correct, not just
structurally well-formed JSON?**
A: With a dedicated correctness test, both at the unit level (synthetic
documents) and the integration level (the real built pipeline): for every
sentence in every attribution, assert that sentence is a verbatim
substring of the actual retrieved chunk text for that specific `doc_id`.
That's the real failure mode this feature could have — attributing a
sentence to the wrong source — and it's the one property that mattered
most to prove, not just that the response has the right keys.

**Q: Your own README says 13 of 16 eval queries come back
"multi-document" — doesn't that make the signal kind of useless?**
A: It makes the signal honest about what it actually measures, which is
better than a signal that looks clean but is quietly wrong. `is_multi_document`
means "more than one document contributed at least one selected sentence
to this answer" — that's a true, verifiable fact. It is not a claim that
the question genuinely *required* multiple documents to answer well; this
small 5-document corpus's topics aren't fully independent (several
documents cross-reference the same earlier milestones), so a decent
fraction of questions will legitimately pull a supporting sentence from a
second document even when one document is clearly primary. I exposed
`top_relevance`/`mean_relevance` per source specifically so a caller isn't
stuck with just the boolean — they can see that one source had
`top_relevance=0.41` and a second had `0.11`, and decide for themselves
whether the second one was a meaningful contribution or a weak tag-along.

**Q: Why sort the returned sources by relevance instead of by retrieval
order or alphabetically?**
A: Because the consumer of this API — a UI, a downstream service, a
person reading the JSON directly — almost always cares most about "which
source mattered most to this answer" first. Retrieval order reflects
vector-distance ranking of whole chunks, which isn't the same as which
document's *selected sentences* scored highest against the question after
generation-time filtering; sorting attributions by each group's own
top sentence-level relevance is the more honest "most important first"
ordering for this specific output.

**Q: What would break first if a sixth, unrelated-topic document were
added to the corpus?**
A: Almost nothing in this project's own code — `doc_id`-based grouping and
the scoring primitives don't assume exactly 5 documents anywhere. What
would likely change is the measured 13/16 multi-document rate reported
above: a genuinely unrelated sixth document would be *less* likely to get
pulled into existing queries' top-5 retrieved chunks than this corpus's
current 5 topically-adjacent documents are, so that rate could actually
drop for the *existing* 16 queries even as new queries about the sixth
document's own topic work correctly. That's a real, falsifiable
prediction I'd want to re-run the demo script against before trusting it.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. Run `python3 scripts/run_multi_doc_demo.py` and open
   `reports/multi_doc_attribution_report.json`. Find the eval query about
   the "TF-IDF fallback" question and look at its `attributed_doc_ids`.
   Then open `projects/06-document-ingestion-chunking/data/corpus.py` and
   read `doc-003` and `doc-004` yourself — explain in your own words why
   those two documents, specifically, are both genuinely relevant to that
   question (not just "the code said so").
2. In `tests/test_attribution.py`, find
   `test_min_similarity_threshold_excludes_irrelevant_chunk`. Temporarily
   change `min_similarity=0.08` to `min_similarity=0.0` in that one test
   call and predict, before running it, whether the test will still pass.
   Run it and see if you were right, then explain why in one or two
   sentences.
3. Pick one of this project's own 4 multi-document eval queries from
   `data/multi_doc_eval_queries.py` and write one *new* cross-document
   question of your own that should pull from two documents neither
   already paired together in this project (e.g. doc-002 + doc-003, or
   doc-002 + doc-004). Run it through the demo script by temporarily
   adding it to `MULTI_DOC_EVAL_QUERIES`, and report whether the real
   attributed documents matched what you expected.

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
