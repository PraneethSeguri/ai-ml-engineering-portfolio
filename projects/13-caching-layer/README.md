# Milestone 24: Caching Layer for Repeated Queries & Embeddings

A real, disk-backed cache for the RAG pipeline built in Milestones 16-23:
repeated questions and repeated sentence embeddings are only ever computed
once, proven with real call-counters (not timing alone), and the cache
genuinely survives a process restart because it's backed by a SQLite file
on disk.

## What this is, in plain language

Every time this repo's RAG pipeline answers a question, two expensive
things happen: the question gets turned into a vector (embedding), and
that vector is used to retrieve and generate an answer (standing in for
an LLM call, per this repo's documented no-network-access substitution).
If a user asks the *same* question twice -- or an app restarts and
re-embeds the same document chunks it already indexed -- redoing that
work is pure waste.

This project adds a caching layer in front of both of those expensive
steps:

- **`SqliteCache`** -- a generic key/value cache backed by a real SQLite
  file (`sqlite3`, standard library, no install needed). Not an in-memory
  dict: closing the connection and reopening a fresh one against the same
  file still finds every entry, which is the real "survives a restart"
  property this milestone asks for.
- **`CachingEmbedder`** -- wraps Milestone 8's `SentenceEmbedder`. Caches
  one vector per sentence. A batch with some already-seen sentences and
  some new ones only sends the *new* ones to the real embedder.
- **`CachingRagPipeline`** -- wraps Milestone 19's `RagPipeline`. Caches
  the full answer per (question, n_results) pair. A repeated question
  never touches retrieval or generation again -- it's a single SQLite
  read.

Real numbers from `scripts/run_caching_demo.py`, run against Milestone
17's 16 hand-labeled eval questions through the real Milestone 19
pipeline:

| Pass | Real underlying `.ask()` calls | Wall-clock time |
|---|---|---|
| Cold (16 new questions) | 16 | 0.0417s |
| Warm (same 16 questions repeated) | **0** | 0.00036s |

That's a **116.8x** wall-clock speedup on the warm pass, and -- the part
that actually matters, not just the timing -- **zero** real calls into the
underlying pipeline on the warm pass. A brand-new `RagPipeline` +
`CachingRagPipeline` pair, pointed at the same cache file, also answered
the first eval question with **zero** real `.ask()` calls, because the
answer was already sitting on disk from the prior run (see "Real test
output" below for the full JSON).

## Architecture

```mermaid
flowchart TD
    subgraph "Milestone 24 (this project)"
        CE["CachingEmbedder"]
        CP["CachingRagPipeline"]
        SC["SqliteCache\n(sqlite3 file on disk)"]
    end

    subgraph "Reused unchanged (import, not copy)"
        SE["Milestone 8\nSentenceEmbedder"]
        RP["Milestone 19\nRagPipeline\n(retrieve + generate)"]
    end

    Q["Question"] --> CP
    CP -- "cache key:\nsha256(question, n_results)" --> SC
    SC -- "HIT" --> A1["Cached RagAnswer\n(no retrieval, no generation)"]
    SC -- "MISS" --> RP
    RP --> SC2["SqliteCache.set(...)"]
    SC2 --> A2["Real RagAnswer"]

    Sents["Sentences to embed"] --> CE
    CE -- "cache key:\nsha256(embedder fingerprint, sentence)" --> SC
    SC -- "HIT" --> V1["Cached vector"]
    SC -- "MISS (uncached subset only)" --> SE
    SE --> SC3["SqliteCache.set(...)"]
    SC3 --> V2["Real vector"]

    SC -.->|"same cache_entries table\n(persists across process restarts)"| SC
```

## Why two separate wrappers instead of one cache

"Repeated queries" and "repeated embeddings" are the same underlying
problem (hash a deterministic input, skip recomputation on a hit), but
they sit at genuinely different layers:

- An embedding cache hit still has to go through retrieval + generation
  for a *new* question that happens to reuse an already-embedded chunk.
- A query/answer cache hit skips retrieval and generation entirely for a
  question asked before.

Layering two thin, purpose-specific wrappers (`CachingEmbedder`,
`CachingRagPipeline`) over one well-tested generic primitive
(`SqliteCache`) gives both properties independently, matches this repo's
existing "import, don't copy" discipline, and keeps each wrapper's tests
focused on one real question: *did the expensive underlying call actually
get skipped?*

## Implementation guide

### Running it

```bash
cd projects/13-caching-layer
python3 -m pytest tests/ -v          # 33/33 tests
python3 scripts/run_caching_demo.py  # real cold/warm timing + call counts
cat reports/caching_report.json      # the full machine-readable report
```

No `pip install` is needed beyond what every other project in this repo
already uses (`pytest`, `numpy`, `scikit-learn` -- all already installed);
`sqlite3` and `hashlib`/`json` are standard library.

### Key design decisions and trade-offs

1. **SQLite over `functools.lru_cache` or a plain dict.** An in-process
   cache only lives as long as the process. The real milestone
   requirement -- caching surviving "repeated queries," plausibly across
   restarts of a long-running RAG API -- needs something that persists to
   disk. Proven directly in `test_real_persistence_across_a_close_and_reopen`
   and the demo's "fresh process" section above.
2. **JSON values, not pickled Python objects.** A cache file that might be
   copied between environments shouldn't be able to execute arbitrary code
   on load. Every value this project ever caches (embedding vectors,
   `RagAnswer` fields) is plain JSON-serializable data.
3. **Cache key includes an embedder fingerprint, not just the sentence
   text.** `SentenceEmbedder.encode()`'s output depends on the fitted TF-IDF
   vocabulary and SVD projection, not just the input string. Caching by
   text alone would silently return a stale, wrong-shaped vector after a
   re-fit with a different corpus or `n_components`. The fingerprint hashes
   the real fitted vocabulary, `n_components`, and `random_state` together.
   A documented limitation surfaced while building this: on a very small
   corpus (6 sentences), `TruncatedSVD`'s randomized solver can converge to
   the *same* singular vectors for two different `random_state` values at a
   fixed `n_components` -- the cache-namespace separation is still real
   (proven by distinct fingerprints), but "different random seed" alone
   isn't a reliable way to force numerically different vectors on a tiny
   matrix, so the test that needs genuinely different vectors uses two
   different `n_components` values instead (see `test_cached_embedder.py`).
4. **Query cache key normalizes case and whitespace.** "What is
   overfitting?" and "what is overfitting?" are the same question to a real
   user; normalizing before hashing means both hit the same cache entry.
   Documented trade-off: a corpus where case carries real meaning (code
   identifiers, proper nouns that are also common words) would want a
   case-sensitive variant -- not needed by this repo's text corpus, so not
   built, but worth knowing before reusing this module elsewhere.
5. **`n_results` is part of the query cache key.** Asking the same question
   with a different `n_results` can genuinely change the answer (more or
   less context reaches the generator), so it's treated as a different
   cache entry, not folded into "the same question" -- a real correctness
   requirement, tested directly (`test_same_question_different_n_results_is_a_real_miss_each_time`).
6. **Composition, not inheritance.** `CachingRagPipeline` wraps a
   `RagPipeline` instance rather than subclassing it, so Milestone 19's own
   tests stay untouched and this wrapper's unit tests can run against a
   tiny fake pipeline (microseconds) in addition to the real one
   (integration coverage), rather than requiring the full real pipeline for
   every single test.

## Real test output

```
python3 -m pytest tests/ -v
...
33 passed in 1.39s
```

Repo-wide (`bash scripts/check.sh`, run after adding this project):
**all 13 projects' lint + tests green, 569 total project tests passing,
secret scan clean.**

Real demo output (`python3 scripts/run_caching_demo.py`):

```json
{
  "milestone": 24,
  "title": "Caching layer for repeated queries/embeddings",
  "query_cache_demo": {
    "n_questions": 16,
    "cold_pass_seconds": 0.041713,
    "warm_pass_seconds": 0.000357,
    "speedup_factor": 116.78,
    "real_ask_calls_after_cold_pass": 16,
    "real_ask_calls_after_warm_pass": 16,
    "real_ask_calls_added_by_warm_pass": 0,
    "cache_stats": {"hits": 16, "misses": 16, "total": 32, "hit_rate": 0.5}
  },
  "persistence_demo": {
    "question": "What is overfitting in machine learning?",
    "real_ask_calls_against_fresh_process": 0,
    "rows_found_on_disk_before_this_call": 16
  },
  "embedding_cache_demo": {
    "n_sentences": 16,
    "cold_pass_seconds": 0.001174,
    "warm_pass_seconds": 0.000157,
    "speedup_factor": 7.48,
    "real_encode_calls_after_cold_pass": 1,
    "real_encode_calls_after_warm_pass": 1,
    "mixed_batch_seconds": 0.000936,
    "real_encode_calls_after_mixed_batch": 2,
    "real_sentences_encoded_total": 18,
    "cache_stats": {"hits": 24, "misses": 18, "total": 42, "hit_rate": 0.5714}
  }
}
```

(Full report also saved to `reports/caching_report.json`.)

A real bug found and fixed while building this: the first version of
`run_persistence_demo()` in `scripts/run_caching_demo.py` called
`cache.count()` *after* `cache.close()`, which raised
`sqlite3.ProgrammingError: Cannot operate on a closed database` the first
time the script actually ran end-to-end. Fixed by reading the count before
closing the connection -- a reminder that "the tests pass" and "the demo
script runs end-to-end" are two different, both-necessary checks (the unit
tests mocked/used fresh `SqliteCache` objects per test and never happened
to exercise this exact close-then-query ordering).

## Interview prep

**Q1: Why build a custom SQLite cache instead of using Redis or
`functools.lru_cache`?**
In this project, `functools.lru_cache` only lives inside one Python
process -- it can't prove the "survives a restart" property a real
caching layer in front of an LLM needs. Redis would be the right call for
a multi-instance, networked service, but it's a separate process/service
to run and isn't needed for a single-instance local project with no
network access to install it anyway. SQLite gives real persistence with
zero extra infrastructure, which is the right trade-off here -- but I'd
reach for Redis (or a managed cache) the moment multiple service instances
need to share one cache.

**Q2: How do you prevent a stale cache from silently returning wrong
embeddings after you retrain or refit your embedding model?**
I hash the model's actual fitted state into the cache key, not just the
input text -- in this project, the fitted TF-IDF vocabulary plus
`n_components`/`random_state`. Two different fitted embedders get
provably disjoint cache namespaces, so a refit never collides with stale
vectors from before. I verified this directly with a test asserting two
differently-configured embedders produce different fingerprints.

**Q3: What's the actual performance win here, and when would caching
*not* help?**
In my demo, repeating the same 16 questions was about 117x faster
wall-clock, with real `.ask()` calls dropping from 16 to 0 on the repeat
pass. Caching helps when there's real repetition in the input
distribution -- a support bot answering common questions, or a service
restarting and re-embedding the same documents. It doesn't help (and adds
pure overhead) for a workload where every query is genuinely unique --
there, the SQLite round-trip for a guaranteed miss is wasted work, which
is also why I kept hit/miss accounting in the cache itself, so a real
deployment can monitor its actual hit rate and decide if caching is
pulling its weight.

**Q4: Why cache the whole `RagAnswer`, not just the retrieved chunks?**
Retrieval is cheaper than generation in this pipeline (a vector lookup vs.
sentence-level relevance scoring across all retrieved chunks). Caching
only the retrieved chunks would still re-run generation on every repeated
question -- the more expensive step. Caching the final answer makes a true
repeat genuinely free: one SQLite read, nothing else.

**Q5: How did you make sure your tests actually prove the cache avoids
redundant work, rather than just checking that two return values are
equal?**
Equal return values alone don't prove anything skipped happened -- a
cache that silently recomputed the same deterministic result twice would
pass that check too. Every wrapper (`CachingEmbedder`, `CachingRagPipeline`)
exposes a real counter (`real_encode_calls`, `real_ask_calls`) incremented
only at the point the underlying expensive call actually happens, and the
tests assert directly on that counter -- e.g. `real_ask_calls == 1` after
asking the same question twice. That's the actual, falsifiable claim this
milestone needs, not an inference from timing.

**Q6: What's a real limitation of this caching layer, stated honestly?**
Two: first, there's no cache invalidation or TTL -- if the underlying
corpus changes (a document is edited or removed), a cached answer can go
stale and nothing here notices. A production version would need either a
content-hash-based key that changes when the index changes, or an
explicit invalidation hook tied to re-indexing. Second, on a very small
corpus, I found `TruncatedSVD`'s random seed doesn't always produce
numerically distinct embeddings (documented above) -- the fingerprinting
still namespaces correctly by vocabulary/dimensionality, but it's a
reminder that "looks different in theory" needs checking against the real
numbers before you rely on it for a test.

## Hands-on assignment for you (beginner-friendly, ~20-30 min)

1. Open `reports/caching_report.json` after running
   `python3 scripts/run_caching_demo.py` yourself. Compare your own
   `speedup_factor` for the query cache to the 116.78x in this README --
   machine speed varies, but the `real_ask_calls_after_warm_pass -
   real_ask_calls_after_cold_pass` should always be exactly `0` on your
   machine too. If it isn't, something about the cache key is wrong --
   what would you check first?
2. Open `src/cached_pipeline.py` and find `_normalize_question`. Change it
   to *not* lowercase the question, rerun
   `tests/test_cached_pipeline.py::test_cache_hit_is_case_and_whitespace_insensitive`,
   and confirm it now fails. In one or two sentences, explain in your own
   words why that test is checking a real design choice, not an
   implementation detail.
3. In `src/cached_embedder.py`, `_fingerprint_embedder` hashes the
   embedder's vocabulary, `n_components`, and `random_state`. Suppose two
   `SentenceEmbedder` instances are fitted on the exact same corpus with
   the exact same `n_components` and `random_state` -- are they guaranteed
   to produce the same fingerprint? Check `SentenceEmbedder.fit()` in
   `projects/02-embeddings-semantic-search/src/embeddings.py` to confirm
   your answer, then try it for real with a short Python snippet.

Report back in chat what you found for #1 and #2 -- that's what gets
logged in `LEARNING_VERIFICATION.md` as actually verified by you.
