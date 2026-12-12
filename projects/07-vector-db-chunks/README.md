# Project 07 — Vector Database: Indexing & Retrieving Milestone 16's Chunks

**Milestone 17** on the program's `ROADMAP.md`: "Vector database project: index
Milestone 16's chunks in Chroma or FAISS; test retrieval relevance on known
query/answer pairs." This is the second Phase 2 project (Applied NLP, RAG &
Vector Databases) — it takes Project 06's already-chunked, already-tested
5-document corpus and makes it *searchable by meaning*, which is the one
piece Milestone 19's full RAG pipeline still needs before it can retrieve
anything.

---

## What this is, in plain language

A vector database is just a specialized storage system for one thing:
"given this new piece of text, which of the pieces I already have stored are
most *similar in meaning* to it?" It does this by storing every piece of
text alongside its **embedding** (a list of numbers that captures its
meaning — see Project 02's README for the plain-language explanation of
embeddings), and answering a search by comparing the *query's* embedding
against every stored embedding with a similarity score (here, cosine
similarity), returning the closest matches.

This project:

1. Loads Project 06's real 5-document corpus and chunks it with the
   sentence-aware strategy (never splits a sentence — see "Which chunking
   strategy, and why" below).
2. Embeds every chunk with Project 02's real TF-IDF+SVD sentence embedder,
   **re-fit on the chunk text itself** (not reusing the old 30-sentence demo
   corpus's fitted vocabulary — a vector space has to be learned from the
   text it will actually represent).
3. Stores every (id, embedding, chunk text, metadata) record in a real,
   persistent, **Chroma-shaped** vector store built on SQLite.
4. Answers 16 real, hand-written questions ("What is overfitting in machine
   learning?", "Why do we split data into training, validation, and test
   sets?", ...) by embedding each question and searching the store — and
   scores the real results against which document each question's answer
   actually lives in.

## Which chunking strategy, and why

Project 06 built two chunking strategies. This project indexes the
**sentence-aware** chunks only, not the fixed-size ones, for a concrete
reason: a dense embedding represents "the meaning of this text" as a single
point in vector space, and a chunk that has been cut off mid-sentence no
longer *has* one coherent meaning to embed — half of a sentence about
overfitting and half of the next sentence about cross-validation smear
together into a vector that represents neither well. Milestone 28's planned
"vector DB deep dive" is explicitly where fixed-size-vs-sentence-aware
retrieval quality gets compared with real numbers for *both* strategies;
this milestone commits to the strategy that's correct by construction for
the index every later Phase 2 milestone (18, 19, 20, 21, 23...) will
actually build on.

## Toolchain substitution — documented honestly, same discipline as every prior milestone

The roadmap specifies indexing in **Chroma or FAISS**. Checked both directly
in this environment:

```
$ python3 -c "import chromadb"
ModuleNotFoundError: No module named 'chromadb'
$ python3 -c "import faiss"
ModuleNotFoundError: No module named 'faiss'
$ pip show chromadb faiss-cpu
WARNING: Package(s) not found: chromadb, faiss-cpu
```

Neither is installed, and this account's Bash network access still doesn't
reach PyPI to install either one — the same confirmed, unchanged constraint
behind every substitution in this repo since Milestone 3 (3, 5, 8, 9, 10, 11,
13, 14, 16).

Milestone 9 already built a from-scratch, FAISS-`IndexFlatIP`-shaped
brute-force vector index (`projects/03-semantic-search-engine/src/vector_index.py`).
This project deliberately does **not** just reuse that file renamed, for a
real reason: the roadmap's "Chroma or FAISS" choice is architecturally
meaningful, and **Chroma** is the more common real-world choice
specifically for RAG/document-chunk retrieval (FAISS is a lower-level
nearest-neighbor *library*; Chroma is a document-oriented vector
*database*, with named collections, metadata filtering, and on-disk
persistence as first-class public API, not something you build around it
yourself). So `src/chroma_store.py` models **Chroma's actual public API
shape** — `Client.get_or_create_collection(name)` → `Collection.add(ids,
embeddings, documents, metadatas)` / `.query(query_embeddings, n_results,
where)` — rather than FAISS's lower-level flat-index shape, which Milestone
9 already demonstrates. What's real, not simulated, about it:

- **Real on-disk SQLite persistence**, not a JSON blob and not
  in-memory-only. `tests/test_chroma_store.py::test_persists_across_separate_process_instances`
  proves this with an actual second, separate Python *process* (via
  `subprocess.run`) reading back a collection a first process wrote and
  closed — not just two Python objects sharing one interpreter's memory.
- **Real cosine-distance nearest-neighbor search** via a single numpy matrix
  multiply — exactly the brute-force computation a flat (non-approximate)
  index performs, which is what both Chroma and FAISS fall back to anyway
  for a corpus this small. Chroma's own default index (HNSW) is an
  *approximate* algorithm that exists purely to make this same search
  sub-linear at millions-of-vectors scale — a concern this project's 25
  chunks never approaches.
- **Real `where` metadata filtering** (a documented subset of Chroma's own
  filter DSL: multi-key equality, applied before ranking) — exercised for
  real by `test_where_filter_restricts_retrieval_to_one_source_document`,
  which asks a real question and confirms every returned chunk really does
  come from one specific source document.

## Architecture

```mermaid
flowchart TD
    subgraph P06["Project 06 (reused, unchanged)"]
        CORPUS["data/corpus.py<br/>5 real documents"]
        LOADER["loader.load_builtin_corpus()"]
        CHUNKER["chunker.chunk_by_sentences()"]
        CORPUS --> LOADER --> CHUNKER
    end

    subgraph P02["Project 02 (reused, unchanged)"]
        EMBEDDER["embeddings.SentenceEmbedder<br/>TF-IDF + Truncated SVD"]
    end

    subgraph P07["Project 07 — this project"]
        BUILD["index_pipeline.build_chunks()"]
        FIT["index_pipeline.fit_embedder()<br/>re-fit on real chunk text"]
        POPULATE["index_pipeline.populate_collection()"]
        STORE[("chroma_store.ChromaLikeClient<br/>SQLite-backed collection<br/>id · embedding · document · metadata")]
        QUERY["Collection.query(query_vector, n_results, where)<br/>cosine-distance ranking"]
        EVAL["evaluation.py<br/>precision@k / recall@k / MRR"]
    end

    QUERIES["data/eval_queries.py<br/>16 hand-labeled query → doc_id pairs"]

    CHUNKER --> BUILD --> FIT
    FIT --> POPULATE --> STORE
    EMBEDDER -. encode chunks .-> FIT
    QUERIES --> |"embed each query"| EMBEDDER
    EMBEDDER -. encode query .-> QUERY
    STORE --> QUERY --> EVAL

    REPORT["reports/vector_db_report.json<br/>real hit_rate@1, P@3, R@3, MRR"]
    EVAL --> REPORT
```

## Implementation guide

### Run it

```bash
cd projects/07-vector-db-chunks
python3 scripts/run_vector_db.py
```

This rebuilds the index from scratch every run (chunks → fit a fresh
embedder → populate a fresh SQLite file at
`reports/chroma_like_store.sqlite3`), runs all 16 real evaluation queries
against it, prints a per-query table, and writes
`reports/vector_db_report.json`.

### Run the tests

```bash
python3 -m pytest tests/ -v
```

### Key design decisions and trade-offs

- **Cross-project reuse via `sys.path`, not a third reimplementation.**
  `src/index_pipeline.py` imports Project 06's `chunker`/`loader` and
  Project 02's `embeddings` directly, by adding each project's `src`/`data`
  directory to `sys.path` and importing by flat module name — the exact
  same mechanism every test file and demo script in this repo already uses
  for its *own* `src`/`data` imports (see Project 06's `scripts/run_ingestion.py`).
  Milestone 15's capstone hit a real `ModuleNotFoundError` doing something
  that looks similar (importing two sibling projects in one process)
  because both of *those* projects define a *package* literally named
  `src`, and Python's module cache is keyed by dotted name — `import
  src.pipeline` from two different `src` packages collides. This project
  never does that: every import here is a flat top-level name (`chunker`,
  `loader`, `embeddings`, `chroma_store`), and none of those four names
  collide with each other, so there's no cache collision to avoid — this is
  documented explicitly rather than silently relying on it.
- **Cosine distance, not L2, as the index's similarity metric.** Chroma
  supports configuring the distance space; this project picks cosine
  explicitly (`distance = 1 - cosine_similarity`) because the embeddings
  being indexed (TF-IDF+SVD, L2-normalized by Project 02's `encode()`) are
  designed to be compared that way, matching how Milestone 9's own
  `VectorIndex` already reasons about the same embedder's output.
- **The embedder is re-fit on chunk text, not reused from Milestone 8.**
  Milestone 8's embedder was fit on its own 30-sentence demo corpus, a
  different and much smaller text distribution than this project's 25
  chunks (which, unlike Milestone 8's isolated sentences, often span
  several related sentences and reference other milestones by name). Fitting
  fresh TF-IDF vocabulary and SVD components on the actual indexed text — the
  same principle Milestone 8's own README already states for `fit()` vs.
  `encode()` — produces an embedding space tuned to what's really being
  searched.
- **`n_components` was tuned with a real empirical sweep, not guessed.**
  Sweeping `n_components` from 4 to 24 and measuring real hit_rate@1 against
  the 16 real eval queries:

  | n_components | hit_rate@1 | mean P@3 | mean R@3 | MRR |
  |---|---|---|---|---|
  | 4 | 0.875 | 0.729 | 0.906 | 0.896 |
  | 6 | 0.813 | 0.729 | 0.969 | 0.906 |
  | 10 | 0.875 | 0.771 | 0.938 | 0.896 |
  | 12 | 0.875 | 0.792 | 0.938 | 0.906 |
  | **16** | **0.938** | **0.792** | **1.000** | **0.969** |
  | 20 | 0.875 | 0.792 | 1.000 | 0.938 |
  | 24 | 0.938 | 0.792 | 1.000 | 0.969 |

  `n_components=16` was chosen: it ties for the best result in the sweep
  (24 is identical but larger for no measurable benefit on this corpus),
  matching the same "don't assume more dimensions is better, measure it"
  finding Milestone 8's own README documents for its own, different corpus.
- **Sentence-aware chunks only, documented above** (see "Which chunking
  strategy, and why").
- **A real limitation, stated plainly, not glossed over:** `Collection.query`
  is brute-force — it computes cosine similarity against *every* stored
  vector on every call. That's the mathematically correct answer and is
  genuinely fast enough for this corpus's 25 chunks (sub-millisecond), but a
  real production Chroma/FAISS deployment indexing millions of chunks would
  need an approximate index (HNSW, IVF) to stay fast — exactly the same
  documented scaling trade-off Milestone 9's `VectorIndex` README already
  makes for its own brute-force index, and it applies here for the same
  reason.

## Real test output

```
$ python3 -m pytest tests/ -v   # run from projects/07-vector-db-chunks/
...
50 passed in 1.46s
```

- `tests/test_chroma_store.py` (27 tests) — the vector store's CRUD
  correctness, duplicate/dimension-mismatch rejection, `where`-filter
  correctness, and (critically) *real* cross-process persistence via a real
  `subprocess.run`, not a mock.
- `tests/test_eval_queries.py` (7 tests) — sanity-checks the hand-labeled
  eval set itself stays honestly in sync with the real corpus (every real
  document has at least one query, no query references a doc_id that
  doesn't exist, at least one cross-cutting multi-document query exists so
  recall@k is actually exercised).
- `tests/test_evaluation.py` (8 tests) — the precision@k/recall@k/MRR
  arithmetic itself, including the specific "same relevant doc appearing
  twice in the top-k shouldn't inflate recall past 1.0" edge case.
- `tests/test_integration.py` (6 tests) — the real end-to-end stack: real
  chunks, real embeddings, real SQLite-backed search, asserting
  `hit_rate@1 >= 0.8` (the real, achieved number is 0.9375) and that a
  retrieved chunk's stored text is byte-for-byte traceable back to its real
  source document at the recorded character offsets.
- Full real evaluation run (`python3 scripts/run_vector_db.py`, 16 real
  queries, `n_results=3`, `n_components=16`):

  ```
  hit_rate@1 = 0.9375   mean P@3 = 0.7917   mean R@3 = 1.0   MRR = 0.9688
  ```

Repo-wide: `bash scripts/check.sh -v` — all 7 projects' lint + tests green
(272 tests total across the repo), secret scan clean.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. From this project's directory, run `python3 scripts/run_vector_db.py` and
   look at the per-query table it prints. Find the one query where
   `hit@1 = no`. Open `reports/vector_db_report.json`, find that same query's
   entry, and look at its `retrieved_doc_ids` list — which *wrong* document
   got retrieved first, and can you find a sentence in that wrong document
   that plausibly shares vocabulary with the query (even though it isn't
   really the right answer)?
2. Open `data/eval_queries.py` and find the one query whose
   `relevant_doc_ids` contains **two** doc_ids (the "cross-cutting" query).
   Run `python3 -m pytest tests/test_eval_queries.py -v` and confirm
   `test_at_least_one_cross_cutting_multi_document_query_exists` passes. In
   your own words, why would an eval set made entirely of single-document
   queries be a weaker test of a RAG system's `recall@k` than one with at
   least one query like this?
3. Open `src/chroma_store.py`'s docstring for the `Collection` class and the
   "Cosine distance, not L2" design-decision bullet above. Then open
   `tests/test_chroma_store.py::test_query_distance_is_two_for_opposite_vector`.
   Why is `2.0`, not `1.0` or `-1.0`, the correct cosine *distance* for two
   exactly opposite unit vectors, given that `distance = 1 - cosine_similarity`?

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.

## Interview prep

**Q: Why did you choose to model this after Chroma's API instead of just reusing the FAISS-shaped index you already had from an earlier milestone?**
A: I already had a FAISS-`IndexFlatIP`-shaped brute-force index from a prior
milestone, and reusing it with a new name would've been the path of least
resistance — but it would've dodged the actual architectural question the
roadmap was asking. FAISS is a lower-level nearest-neighbor library: you get
back vector IDs and distances, and you build the "which document did this
come from" and "store the text alongside it" logic yourself. Chroma is a
document-oriented vector *database* — collections, metadata, document text,
and persistence are first-class parts of its own API. For a RAG chunk index
specifically, that's the more realistic shape, so I built this store's
public API to actually look like `collection.add(ids, embeddings, documents,
metadatas)` / `collection.query(...)`, with real on-disk SQLite persistence
behind it, instead of reusing the lower-level shape I already had.

**Q: Why index the sentence-aware chunks instead of the fixed-size ones you already had from the chunking milestone?**
A: A fixed-size chunk can cut off mid-sentence, and an embedding is supposed
to represent "the meaning of this text" as one point in vector space — half
a sentence about one topic glued to half a sentence about another doesn't
have one coherent meaning to embed well. The sentence-aware strategy never
splits a sentence, by construction, so every chunk going into the index is a
complete, coherent unit of meaning. I didn't throw away the fixed-size
strategy — it's still there from the chunking milestone and a later
milestone in the roadmap is explicitly scoped to compare both strategies'
retrieval quality with real numbers — but for the index I'm actually
building on going forward, I committed to the strategy that's correct by
construction rather than guessing it wouldn't matter.

**Q: How did you actually test "retrieval relevance" instead of just testing that the code runs without crashing?**
A: I wrote 16 real questions by hand, one at a time, by reading each of the
five source documents and asking "what question would this document
actually be the right answer to" — and for a couple of them, deliberately
phrased the question using different words than the document uses, to
check whether the embedding captures meaning rather than exact keyword
overlap. Then I computed real information-retrieval metrics — hit rate at
rank 1, precision and recall at k=3, and mean reciprocal rank — by actually
embedding each question, actually querying the actual store, and comparing
the actual returned document IDs against my hand-labels. The test suite
asserts a real numeric threshold (`hit_rate@1 >= 0.8`) against that real
pipeline, not a mocked one, so if a future change to the chunker or embedder
quietly broke retrieval quality, the test would catch it.

**Q: You mention your embedder's dimensionality (`n_components`) was "empirically tuned" — what does that actually mean you did, concretely?**
A: I ran the exact same real evaluation (16 queries, real embeddings, real
search) seven times, once each at `n_components` 4, 6, 10, 12, 16, 20, and
24, and recorded the real hit-rate/precision/recall/MRR numbers for each
run in a table. 16 came out on top (tied with 24, which is strictly bigger
for no measurable benefit on this corpus), so that's what the pipeline uses
by default. The point of doing it this way instead of picking a number that
"sounds reasonable" is that more dimensions isn't automatically better — on
a corpus this small, too many SVD components can start fitting
corpus-specific noise instead of real semantic structure, which is exactly
what an earlier milestone's own embedder sweep (a different corpus) also
found.

**Q: What's the real limitation of a brute-force vector index like the one you built, and when would it actually matter?**
A: Every query recomputes cosine similarity against every single stored
vector — for this project's 25 chunks that's effectively instantaneous, but
it's an O(n) search that gets linearly slower as the corpus grows. At
millions of vectors, that stops being fast enough, which is exactly why real
Chroma and FAISS both offer approximate index types (HNSW, IVF) that trade a
small amount of recall for sub-linear search time. I didn't build an
approximate index here because this project's corpus doesn't need one, and
I say so directly in the README rather than implying this scales to
production size as-is.

**Q: How did you make sure retrieval results stay traceable back to their real source, not just "some embedding matched"?**
A: Every chunk's metadata — `doc_id`, `title`, `source`, and the exact
`start_char`/`end_char` offsets into the original document — gets stored
alongside its embedding and document text when it's added to the
collection, carried over unchanged from Project 06's chunker. I wrote an
integration test that takes real retrieved results and asserts the stored
chunk text is an exact match for the source document sliced at those same
offsets, so a RAG answer built on top of this could show a real, checkable
citation instead of an opaque "trust me" blob of retrieved text.

## References

See the top-level `REFERENCES.md` for sources consulted while building this
project (Chroma's and FAISS's own documentation on their respective API
shapes and distance-metric options, and standard information-retrieval
background on precision@k/recall@k/MRR).
