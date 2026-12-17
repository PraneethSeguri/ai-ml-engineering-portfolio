# Project 17 — Vector DB Deep Dive: VectorIndex vs. ChromaLikeClient, Head-to-Head

**Milestone 28** on the program's `ROADMAP.md`: "Vector DB deep dive: compare
two vector stores (e.g. FAISS vs. Chroma) on the same dataset — indexing
speed, recall, memory — documented with real numbers." This project also
closes out a promise Milestone 17's README made and deliberately left open:
"Milestone 28's planned 'vector DB deep dive' is explicitly where
fixed-size-vs-sentence-aware retrieval quality gets compared with real
numbers for *both* strategies."

---

## What this is, in plain language

Two earlier milestones each built their own vector store, for honest
toolchain-substitution reasons (neither FAISS nor Chroma is installable in
this environment — no PyPI network access; see each project's README):

- **Milestone 9** (`projects/03-semantic-search-engine/src/vector_index.py`)
  built `VectorIndex` — an in-memory numpy array, shaped like FAISS's
  `IndexFlatIP`: exact (brute-force) cosine-similarity search, no on-disk
  persistence unless you call `.save()`.
- **Milestone 17** (`projects/07-vector-db-chunks/src/chroma_store.py`)
  built `ChromaLikeClient`/`Collection` — a SQLite-backed store, shaped
  like chromadb's public `Client.get_or_create_collection(...).add(...)
  / .query(...)` API: every `.add()` call commits to disk immediately.

Both were tested and used separately, in two separate projects, on two
separate runs. Neither project ever put them side-by-side on identical
input. This project does that: it builds **one** shared set of chunks and
embeddings, feeds the *exact same* vectors into both stores in the same
process, and measures four things that actually matter when picking a
vector store for a real system:

1. **Indexing speed** — wall-clock time to add every vector.
2. **Query speed** — wall-clock time per nearest-neighbor search, averaged
   over many repeated runs for stability.
2. **Retrieval quality** — precision@k, recall@k, hit-rate@1, and mean
   reciprocal rank (MRR), scored against the same 16-question hand-labeled
   eval set Milestone 17 built.
3. **Memory and disk footprint** — peak Python heap allocation during
   indexing (`tracemalloc`), and bytes actually written to disk.

A second, independent comparison answers a question Milestone 17 raised but
never tested: does **how you chunk** the documents (whole sentences vs.
fixed character windows) actually change retrieval quality, or was that
just a plausible-sounding assumption?

---

## Architecture

```mermaid
flowchart TD
    subgraph Shared input, built once
        A[Milestone 16 corpus: 5 documents] --> B["chunk_by_sentences()\n(25 chunks)"]
        A --> B2["chunk_fixed_size()\n(18 chunks)"]
        B --> C["SentenceEmbedder.fit + encode\n(fresh per chunk set)"]
        B2 --> C2["SentenceEmbedder.fit + encode\n(fresh per chunk set)"]
    end

    subgraph "Part 1: store benchmark (sentence-aware chunks only)"
        C --> D[VectorIndex\nin-memory numpy, FAISS IndexFlatIP-shaped]
        C --> E[ChromaLikeClient / Collection\nSQLite-persisted, Chroma-shaped]
        D --> F[time .add· / time .search· / tracemalloc / file size]
        E --> F
        F --> G["evaluate_query() x16\n(Milestone 17's eval harness)"]
    end

    subgraph "Part 2: chunking-strategy comparison"
        C --> H[ChromaLikeClient: sentence_aware index]
        C2 --> I[ChromaLikeClient: fixed_size index]
        H --> J["evaluate_query() x16 each"]
        I --> J
    end

    G --> K[reports/deep_dive_results.json]
    J --> K
```

---

## What the numbers actually show

Real output from `python3 scripts/run_deep_dive.py` (25 sentence-aware
chunks, embedding dim 16, 16 eval queries, top_k=3, query timing averaged
over 20 repeats of all 16 queries = 320 timed searches per store):

### Part 1 — VectorIndex vs. ChromaLikeClient, identical vectors

| metric | VectorIndex (FAISS-shaped) | ChromaLikeClient (Chroma-shaped) |
|---|---|---|
| indexing time | ~0.0006s | ~0.005s (≈8x slower) |
| query time, mean | ~0.000008s | ~0.00013s (≈15x slower) |
| peak memory during index (tracemalloc) | 6KB | 14KB |
| on-disk footprint | 6KB (`.npy` + JSON manifest) | 36KB (SQLite file) |
| hit_rate@1 | 0.9375 | 0.9375 |
| mean precision@k | 0.7917 | 0.7917 |
| mean recall@k | 1.0000 | 1.0000 |
| mean reciprocal rank | 0.9688 | 0.9688 |

**The retrieval-quality numbers are identical, and that's the headline
finding, not a bug.** Both stores run the *exact same math* — brute-force
cosine similarity over the same vectors — so for an exact (non-approximate)
index, which store you pick cannot change *what* comes back, only *how
fast* and *how durably*. `tests/test_bench_harness.py::test_run_full_benchmark_exact_brute_force_search_gives_identical_retrieval_quality`
locks this in as a real, checked assertion, not an assumption.

Where they genuinely differ is architecture, and the numbers explain why:
`VectorIndex` is faster at both indexing and querying and uses less memory
and disk, because it does less — no SQLite transaction/commit overhead, no
on-disk durability per write, no separate collection/metadata table, no
JSON (de)serialization of metadata per row. `ChromaLikeClient` pays all of
that overhead in exchange for something `VectorIndex` doesn't give you for
free: every `.add()` is durable immediately (survives a process crash —
proven for real with a separate-process test in Milestone 17,
`test_persists_across_separate_process_instances`), and a real vector
database needs that durability at production scale, where "lose everything
on crash" isn't acceptable. At this corpus's scale (25 vectors), the
absolute difference is microseconds either way and doesn't matter in
practice — the comparison is about which trade-off the *architecture*
makes, which is exactly what the roadmap asked this milestone to document.

### Part 2 — sentence-aware vs. fixed-size chunking, same corpus

| metric | sentence_aware (25 chunks) | fixed_size (18 chunks) |
|---|---|---|
| mean chunk length | 284.5 chars | 366.9 chars |
| hit_rate@1 | 0.9375 | 1.0000 |
| mean precision@k | 0.7917 | 0.8333 |
| mean recall@k | 1.0000 | 1.0000 |
| mean reciprocal rank | 0.9688 | 1.0000 |

**This genuinely surprised the plan.** Milestone 17's README predicted
sentence-aware chunking would retrieve *better*, reasoning that a
mid-sentence cut produces an embedding for "half of one idea and half of
another" that represents neither well. On this real eval set, fixed-size
chunking scored *at least as well on every metric, and strictly better on
three of four* (hit_rate@1, mean precision@k, MRR).

**Why, read honestly rather than explained away:** this 5-document, 16-query
eval set is small — a single query flipping from "near miss" to "exact hit"
moves hit_rate@1 by 1/16 ≈ 0.0625, which is most of the entire gap above.
Fixed-size chunks here average 367 characters vs. 284 for sentence-aware
(fewer, larger chunks for the same corpus), meaning the fixed-size index
often has *more topically-complete context per chunk* purely as a side
effect of less-aggressive splitting, not because mid-sentence cuts helped.
The right conclusion from a 16-query eval set is **not** "fixed-size
chunking is better" — it's that the *quality difference between these two
strategies, at this corpus size, is too small to be decided by this test
set alone**, and Milestone 17's reasoning about embedding coherence
(a mid-sentence cut is semantically incoherent *by construction*, independent
of sample size) remains the stronger argument for a larger corpus where
chunk-boundary effects average out. The honest finding this milestone adds
is: **the predicted quality gap did not clearly show up on real,
measured numbers at this scale** — worth a repeat on a larger corpus if one
is added in a future milestone, not worth reversing Milestone 17's design
choice on 16 queries.

---

## Implementation guide

### Run it

```bash
cd projects/17-vector-db-deep-dive
python3 scripts/run_deep_dive.py
```

Prints both comparison tables to stdout and writes the full machine-readable
results to `reports/deep_dive_results.json`. Also writes, as real evidence
of the measured on-disk footprint (not an estimate): `reports/vector_index_saved/`
(the `VectorIndex`'s `.npy` + manifest) and `reports/chroma_bench_store.sqlite3`
(the `ChromaLikeClient`'s SQLite file).

### Run its tests

```bash
cd projects/17-vector-db-deep-dive
python3 -m pytest tests/ -v
```

### Key design decisions and trade-offs

- **Build the shared corpus/embeddings exactly once, outside both
  benchmarks.** This is the single most important decision in this
  project: if each store re-embedded the text independently, any timing or
  quality difference could be explained away as "different embedder runs,"
  not a real store difference. Both stores see bit-identical `float64`
  vectors.
- **Separate `tracemalloc` sessions per store**, with an explicit `gc.collect()`
  before each, so one store's Python-level allocations can never leak into
  the other's peak-memory reading.
- **Query timing is averaged over 20 repeats of the full 16-query eval
  set** (320 timed single-query searches per store), not a single run per
  query — a single `time.perf_counter()` call at microsecond scale is
  dominated by measurement noise and scheduling jitter; repeating and
  averaging is necessary for the numbers to mean anything.
- **On-disk footprint is measured by actually writing to disk and checking
  real file sizes** (`Path.stat().st_size`, summed over every file
  `VectorIndex.save()` writes; the single SQLite file's size for
  `ChromaLikeClient`) — not estimated from vector count × dim × 8 bytes,
  which would miss real overhead like JSON metadata, SQLite's page/index
  structure, and Python object overhead.
- **The chunking comparison reuses `ChromaLikeClient` for both strategies**
  (not `VectorIndex`), so that comparison isn't confounded by which *store*
  is used — only the *chunking strategy* varies between the two runs.
- **Chose not to inflate the corpus or eval set to manufacture a cleaner
  result.** The honest finding above (Part 2) is less tidy than "sentence-
  aware chunking wins" would have been, but it's what the real numbers at
  this corpus's actual scale show, and overstating confidence from 16
  queries would be a worse mistake than reporting the ambiguity plainly.

---

## Interview prep

**Q: You built both a FAISS-shaped and a Chroma-shaped vector store from
scratch. Why would you ever choose the SQLite-backed one if it's slower?**
A: Durability. My `VectorIndex` is a pure in-memory numpy array — if the
process crashes before I call `.save()`, every vector is gone. My
`ChromaLikeClient` commits to SQLite on every `.add()`, so it survives a
crash; I actually proved that with a separate-process test in an earlier
milestone, not just by reasoning about it. In my benchmark, the SQLite
store was about 8x slower to index and 15x slower to query on 25 vectors —
but both of those are sub-millisecond at this scale, so in a real system
I'd pick based on whether I need crash durability and metadata filtering,
not microseconds, until the corpus is large enough that the overhead
actually shows up in user-facing latency.

**Q: If two vector stores use completely different storage — numpy array
vs. SQLite — why did they return identical recall and precision numbers?**
A: Because both do *exact* nearest-neighbor search — brute-force cosine
similarity over every stored vector — not an approximate algorithm like
HNSW or IVF. Exact search is deterministic: given the same vectors and the
same query, it returns the same ranked results no matter what storage
engine sits underneath it. The storage layer only affects speed, memory,
and durability — not which results come back. That stops being true the
moment you swap in a real approximate index for scale, which is exactly
the trade-off production vector databases make at millions of vectors.

**Q: How did you make sure your benchmark was actually comparing the
stores, and not something else like embedding variance?**
A: I built the chunk list and ran the embedder exactly once, before either
store existed, and fed the identical `float64` vector array into both.
That's the part I'd flag as the most important design decision in the
whole benchmark — if I'd re-embedded per store, any difference I measured
could just be noise from two separate `fit()` calls, and the comparison
would be meaningless.

**Q: Your chunking-strategy comparison found results that went against your
own earlier prediction. What did you do with that?**
A: I reported it honestly instead of reframing it to match what I expected.
Fixed-size chunking scored at least as well as sentence-aware chunking on
a 16-query eval set, which is the opposite of what I predicted in an
earlier milestone. But I also looked at *why*: with only 16 queries, one
query flipping its top result moves hit-rate by over 6 percentage points,
and the fixed-size chunks happened to average 30% more characters, which
gives more context per chunk independent of sentence-boundary coherence.
So my conclusion wasn't "I was wrong, switch strategies" — it was "this
eval set is too small to settle the question, and the semantic-coherence
argument for sentence-aware chunking is still the stronger reasoning for
a corpus large enough that chunk-boundary noise averages out."

**Q: How would you extend this benchmark to actually matter at production
scale?**
A: Two things. First, scale the corpus up by orders of magnitude — at 25
vectors, brute-force search is instant either way and the *real* question
real vector databases answer (how does search stay fast at millions of
vectors) never gets tested. That's exactly where an approximate index
(HNSW/IVF) would start winning on speed at the cost of some recall, which
this benchmark can't show at this scale. Second, I'd add concurrent-write
and concurrent-read scenarios, since SQLite's commit-per-write behavior
and lock contention under concurrent access is a real difference this
single-threaded benchmark doesn't exercise at all.

**Q: What would you tell a team trying to decide between FAISS and Chroma
for a real RAG project, based on what you learned here?**
A: It's not really "which is faster," it's "what do you need beyond raw
search." If you need named collections, metadata filtering, and durable
persistence as first-class features — which most real RAG systems do, once
you have multiple document sources or need to delete/update documents —
Chroma's API shape gives you that out of the box. If you're doing
lower-level, performance-critical nearest-neighbor search, possibly inside
a larger custom pipeline, and you're willing to build metadata/persistence
yourself, FAISS's lower-level, faster primitive is the better foundation.
My benchmark's actual numbers only matter at genuine scale; the API-shape
and durability trade-off matters immediately, at any scale.

---

## References

- Milestone 9's FAISS-shaped index: `projects/03-semantic-search-engine/src/vector_index.py`
- Milestone 17's Chroma-shaped store and eval harness: `projects/07-vector-db-chunks/src/chroma_store.py`, `src/evaluation.py`, `data/eval_queries.py`
- Milestone 16's chunking strategies: `projects/06-document-ingestion-chunking/src/chunker.py`
- [Chroma documentation](https://docs.trychroma.com/) — the real API this project's `ChromaLikeClient` is shaped after
- [FAISS wiki](https://github.com/facebookresearch/faiss/wiki) — `IndexFlatIP`, the real index this project's `VectorIndex` is shaped after
- [Pinecone: vector database fundamentals](https://www.pinecone.io/learn/vector-database/) — real-world framing of indexing/recall/memory trade-offs at scale
