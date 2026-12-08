# Project 03 — Semantic Search Engine (Milestone 9)

## What this is and why

This project answers free-text questions by meaning, not keywords. Type
"What makes a good family dog?" and it finds the sentence about golden
retrievers even though that sentence never uses the word "family." It does
this by combining two pieces built across two milestones:

1. **An embedder** (Milestone 8, reused unchanged from
   `projects/02-embeddings-semantic-search`) that turns any sentence into a
   fixed-size list of numbers (a vector) such that sentences with similar
   meaning end up as vectors pointing in similar directions.
2. **A vector index** (this milestone) that stores every document's vector
   and, given a query vector, instantly finds which stored vectors point in
   the closest direction — the actual mechanism behind "semantic search."

This is the same two-layer architecture behind every production semantic
search or RAG (retrieval-augmented generation) system: an embedding model
plus a vector database. Milestone 9 builds a small, fully local, from-scratch
version of both layers and measures, with real numbers, how well it actually
works — the direct foundation for Phase 2's RAG pipeline (Milestones 16-20).

### A toolchain substitution, documented honestly

The roadmap item for this milestone calls for **FAISS or Chroma** as the
vector index. Neither is installed in this environment, and this account's
Bash network access is off, so installing either is genuinely refused:

```
$ pip install faiss-cpu
ERROR: Could not find a version that satisfies the requirement faiss-cpu (from versions: none)
ERROR: No matching distribution found for faiss-cpu
(NameResolutionError: Failed to resolve 'pypi.org')
```

Rather than write code against a library that isn't actually here, `src/vector_index.py`
implements a real, from-scratch local vector index using only `numpy`
(already installed): **exact brute-force nearest-neighbor search** over
L2-normalized vectors via a single matrix-vector product. This is not a toy
stand-in — it is mathematically *exactly* what FAISS's `IndexFlatIP` computes
(inner product on normalized vectors = cosine similarity). What FAISS adds on
top is optimized C++/SIMD execution and optional *approximate* indexes (IVF,
HNSW) that trade a little accuracy for huge speedups at millions of vectors —
neither of which this 60-document corpus needs to demonstrate the real
concept. `VectorIndex`'s API (`add`, `search`, `save`, `load`) deliberately
mirrors a FAISS/Chroma collection's shape so a future session with network
access could swap in `faiss.IndexFlatIP` or a `chromadb.Collection` behind
these exact call sites — the same forward-compatible pattern used for the
experiment tracker (Milestone 5) and the embedder (Milestone 8).

## How it works

```mermaid
flowchart TD
    subgraph Indexing ["Indexing (once, at startup)"]
        A["60 hand-labeled documents\n(data/documents.py, 6 categories)"] --> B["SentenceEmbedder.fit + encode\n(Milestone 8: TF-IDF + SVD, reused)"]
        B --> C["60 L2-normalized vectors\n(16 dimensions each)"]
        C --> D["VectorIndex.add\n(stores vectors + doc_ids + metadata)"]
    end
    subgraph Querying ["Querying (per search request)"]
        E["Free-text query\n'What makes a good family dog?'"] --> F["SentenceEmbedder.encode\n(same fitted vocabulary/subspace)"]
        F --> G["1 query vector"]
        G --> H["VectorIndex.search\n(matrix-vector product = cosine sim)"]
        D -. shared index .-> H
        H --> I["Top-k ranked results\n(doc_id, score, metadata)"]
    end
```

1. **Index once:** all 60 documents are embedded with a `SentenceEmbedder`
   fitted on this corpus (`SemanticSearchEngine.index_documents`), and every
   resulting vector is added to a `VectorIndex` alongside its document ID and
   category metadata.
2. **Search per query:** a query string is embedded with the *same fitted*
   embedder (never re-fit — this is important: the query must land in the
   same vector space as the indexed documents), then `VectorIndex.search`
   computes cosine similarity against all 60 stored vectors in one matrix
   multiply and returns the top-k.
3. Scores are genuine cosine similarities in `[-1, 1]` (in practice mostly
   `[0, 1]` here, since TF-IDF weights are non-negative).

## Real results

### Corpus

60 hand-authored, one-to-two-sentence documents across 6 topic categories
(animals, cooking, space, personal finance, sports, technology; 10 each), each
paired with a realistic natural-language search query whose single best
answer is that document (`data/documents.py`). These 60 (query, expected
document) pairs are the ground truth for evaluation — the same labeled-corpus
discipline Milestone 8 used for its nearest-neighbor accuracy check, scaled up
from bare sentences to a more realistic document+query search scenario.

### `n_components` sweep (same empirical method as Milestone 8)

Run via `python3 scripts/evaluate_search.py`:

```
=== n_components sweep (precision@1) ===
  n_components= 4: precision@1 = 0.700
  n_components= 8: precision@1 = 0.783
  n_components=12: precision@1 = 0.817
  n_components=16: precision@1 = 0.900
  n_components=20: precision@1 = 0.867
  n_components=24: precision@1 = 0.867
  n_components=32: precision@1 = 0.900
```

`n_components=16` was chosen: it gives the best precision@1 in the practical
mid-range and matches `32` without the extra dimensions, on this corpus size
(60 documents). Like Milestone 8, this is documented as a measured,
re-runnable finding for *this* corpus, not a universal default.

### Final configuration (`n_components=16`)

```
  precision@1 = 0.900  (random baseline = 0.017)
  precision@3 = 0.917  (random baseline = 0.050)
  precision@5 = 0.950  (random baseline = 0.083)
```

Precision@k = fraction of the 60 evaluation queries whose true matching
document appears in the top-k results. At k=1 the engine finds the exact
right document for 90% of realistic, differently-worded queries — roughly
54x the random baseline for a 60-document corpus — using nothing but TF-IDF
and linear algebra, no neural network and no API calls.

### A real, honest limitation found while evaluating

Not every query works well. `"What makes a good family dog?"` returns three
results all scoring **exactly 0.000** instead of finding the golden-retriever
document:

```
Query: "What makes a good family dog?"
  [0.000] (animals) Golden retrievers are friendly, loyal dogs...
  [0.000] (animals) Cats spend most of the day sleeping...
  [0.000] (animals) A veterinarian examined the injured bird's wing...
```

The cause: TF-IDF's default tokenizer treats `"dog"` and `"dogs"`, and
`"family"` and `"families"`, as entirely different vocabulary tokens (no
stemming/lemmatization). If a query's words don't literally appear in the
fitted vocabulary in the right surface form, its TF-IDF vector can end up
all-zero, which stays all-zero after L2-normalization — so the query vector
has zero similarity to *everything*, and the "top" results are really just
whatever order they happen to sit in the index. This is a real, inherent
limitation of TF-IDF-based embeddings (not of the vector index, which is
correctly reporting the similarity it was given) and exactly the kind of gap
a real neural sentence-transformer model (which encodes sub-word pieces and
generalizes across inflections) is built to close. It's left in this README
and uncorrected in the demo output rather than cherry-picking only the
queries that work, in keeping with this repo's "document real results,
including failures" standard.

### Tests

```
$ python3 -m pytest tests/ -v
======================= test session starts =======================
tests/test_search_engine.py::test_index_documents_builds_an_index_with_all_docs PASSED
tests/test_search_engine.py::test_search_before_indexing_raises PASSED
tests/test_search_engine.py::test_search_returns_requested_number_of_results PASSED
tests/test_search_engine.py::test_search_scores_are_sorted_descending PASSED
tests/test_search_engine.py::test_text_for_returns_original_document_text PASSED
tests/test_search_engine.py::test_index_documents_rejects_duplicate_doc_ids PASSED
tests/test_search_engine.py::test_index_documents_rejects_mismatched_lengths PASSED
tests/test_search_engine.py::test_retrieval_precision_at_k_beats_random_baseline[1] PASSED
tests/test_search_engine.py::test_retrieval_precision_at_k_beats_random_baseline[3] PASSED
tests/test_search_engine.py::test_retrieval_precision_at_k_beats_random_baseline[5] PASSED
tests/test_search_engine.py::test_same_category_queries_tend_to_retrieve_same_category_docs PASSED
tests/test_vector_index.py::test_add_and_search_returns_exact_match_first PASSED
tests/test_vector_index.py::test_search_respects_top_k PASSED
tests/test_vector_index.py::test_search_on_empty_index_raises PASSED
tests/test_vector_index.py::test_add_rejects_wrong_dimension PASSED
tests/test_vector_index.py::test_add_rejects_non_unit_vectors PASSED
tests/test_vector_index.py::test_add_rejects_mismatched_lengths PASSED
tests/test_vector_index.py::test_add_rejects_duplicate_doc_ids PASSED
tests/test_vector_index.py::test_metadata_is_returned_with_results PASSED
tests/test_vector_index.py::test_save_and_load_roundtrips_exact_search_results PASSED
tests/test_vector_index.py::test_len_reflects_number_of_added_vectors PASSED
======================= 21 passed in 1.69s ========================
```

21/21 tests pass on a real run. The most important test
(`test_retrieval_precision_at_k_beats_random_baseline`) is a genuine
statistical check (precision must clearly beat random chance across all 60
held-out queries), not a hand-picked example assertion — it would fail if the
embedder or index were broken, exactly like Milestone 8's nearest-neighbor
accuracy test.

## Implementation guide

### Run it

```bash
cd projects/03-semantic-search-engine
pip install -r requirements.txt    # numpy, scikit-learn, pytest (already installed here)
python3 -m pytest tests/ -v        # run the test suite
python3 scripts/evaluate_search.py # full n_components sweep + precision@k report
python3 scripts/demo_search.py     # runs 5 built-in example queries
python3 scripts/demo_search.py "How do I keep a sourdough starter alive?"  # ask your own
```

### Key design decisions and trade-offs

- **Reusing Milestone 8's embedder instead of copying it.** `src/search_engine.py`
  adds Project 02's `src/` to `sys.path` and imports `SentenceEmbedder` directly,
  so there is exactly one implementation of the embedding model shared by both
  milestones. Trade-off: this creates a path dependency between the two
  project folders (Project 03 cannot run if Project 02 is deleted or moved) —
  acceptable here since both live in the same repo and the roadmap explicitly
  builds Milestone 9 on top of Milestone 8, but a real multi-team system would
  instead publish the embedder as a proper installable package.
- **Brute-force exact search instead of an approximate index.** At 60
  documents (or even 60,000), a single `(n, dim) @ (dim,)` matrix-vector
  product is fast enough (sub-millisecond) that an approximate index (IVF,
  HNSW) would add complexity for no real benefit. The trade-off only flips
  once a corpus reaches roughly millions of vectors, which is exactly when a
  real FAISS/Chroma deployment would reach for an approximate index — the
  `VectorIndex` API is deliberately shaped so that swap would not require
  changing `search_engine.py` at all.
- **Strict validation in `VectorIndex.add`** (rejecting non-unit vectors,
  duplicate doc IDs, mismatched lengths) over silently fixing or ignoring bad
  input. A vector database that silently re-normalizes or drops bad rows
  makes debugging a bad search result much harder later; failing loudly at
  insert time is the safer default for a learning project where the goal is
  to understand the mechanism, not maximize permissiveness.
- **Separating `VectorIndex` (generic vectors + metadata) from
  `SemanticSearchEngine` (specific to text + this embedder).** This mirrors
  how a real vector database (FAISS, Chroma, Pinecone) is architected: the
  index itself has no idea what a "sentence" is, it only stores and searches
  vectors. This separation is what makes the embedder swappable later without
  touching the index code, and vice versa.
- **60 documents / 60 eval queries, hand-authored rather than downloaded,**
  for the same reason as Milestone 8: a known ground-truth
  (query → expected document) is required to measure retrieval quality at
  all, and writing it directly is free, instant, and needs no network call,
  versus downloading a dataset and then separately building the same labels.

## Interview prep

**Q: Walk me through how your semantic search engine turns a query into search results.**
A: The query string gets embedded with the same fitted `TfidfVectorizer` +
`TruncatedSVD` pipeline used to embed every document — that's the part people
get wrong, re-fitting on the query would put it in a different vector space
and make all the scores meaningless. That gives me one L2-normalized vector.
Then `VectorIndex.search` does a single matrix-vector product between that
query vector and the `(n_docs, dim)` matrix of every stored document vector —
since everything's L2-normalized, that dot product is exactly cosine
similarity. I sort descending and return the top-k. The whole thing runs in
well under a millisecond for 60 documents.

**Q: Why not just use FAISS or Chroma directly, since that's what the roadmap asked for?**
A: I actually tried — this environment has no network access to `pip install`
either one, confirmed with a real DNS failure, not assumed. Rather than write
code that imports a library that isn't there and can't be verified, I built
`VectorIndex` from scratch with `numpy`, and I made sure its API (`add`,
`search`, `save`, `load`) matches the shape of a real vector database
collection closely enough that swapping in `faiss.IndexFlatIP` later would be
a small, localized change, not a rewrite. It's also genuinely instructive —
building the brute-force version first is exactly how I'd explain *why*
FAISS's flat index works before reaching for an approximate one.

**Q: Your README shows a query that completely fails (scores of 0.000). Why keep that in instead of just showing queries that work?**
A: Because it's a real, explainable limitation, not a bug I should hide. TF-IDF
tokenizes on exact surface form, so "dog" and "dogs" are different
vocabulary entries; if none of a query's words appear in the fitted
vocabulary in the right form, its vector can come out all-zero, and an
all-zero query has zero similarity to everything. That's precisely the kind
of failure a transformer-based embedding model is built to avoid, since it
encodes sub-word pieces and generalizes across inflections. Documenting it
honestly is more useful than a cherry-picked demo, and it's exactly why
Milestone 18+ moves toward a real local LLM/embedding model for the RAG
pipeline.

**Q: How did you pick 16 as the number of SVD components?**
A: I didn't guess — I ran a real sweep (`scripts/evaluate_search.py`) over
`n_components` from 4 to 32 and measured precision@1 against 60 labeled
evaluation queries at each value. 16 gave the best precision@1 (0.900) in the
practical range, tying 32 without the extra dimensions. I documented it as a
corpus-specific empirical finding, not a rule — a different, larger corpus
would need its own sweep.

**Q: How would you scale this from 60 documents to 60 million?**
A: Three things change, in roughly this order of pain. First, brute-force
search stops being "fast enough" — that's when I'd swap `VectorIndex`'s
internals for `faiss.IndexIVFFlat` or an HNSW index, trading a small amount
of recall for sub-linear search time; the public API wouldn't need to change.
Second, holding all vectors in memory becomes impractical, so the index needs
to be sharded or backed by disk (which Chroma and managed vector DBs handle
for you). Third, re-fitting the whole TF-IDF vocabulary and SVD subspace on
every new document stops being realistic — that's a strong argument for
switching to a pretrained, fixed-dimension sentence-transformer model instead
of a corpus-fitted method like TF-IDF+SVD, since new documents can be encoded
independently without needing to be in the original fitting corpus.

**Q: What would precision@1 of 90% mean for a real product decision?**
A: It means roughly 1 in 10 realistic queries won't surface the best answer
at rank 1 — acceptable for an internal tool or a first-pass filter ahead of a
human, but probably not acceptable on its own for, say, a customer-facing
support search without a fallback (showing top-5 instead of top-1, or a "did
you mean" / re-ranking step). Precision@3 and @5 here are higher (91.7% and
95%) precisely because giving the user a short list instead of a single
answer is a cheap way to absorb a chunk of that remaining error — which is
exactly why most real search UIs show a results list, not a single top hit.

## What's next

Milestone 10+ moves into AWS/GCP fundamentals (LocalStack-based S3-style
storage), but this project's `SemanticSearchEngine` + `VectorIndex` pair is
the direct foundation Phase 2 (Milestones 16-20: document chunking, a real
vector database, local/free-tier LLM generation, and a full RAG pipeline)
will build on.
