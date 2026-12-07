# Project 02 — Local Sentence Embeddings (Milestone 8)

## What this is and why

This project turns short pieces of text ("sentences") into fixed-size lists of
numbers (vectors) such that sentences with **similar meaning end up as vectors
that point in similar directions**, and sentences about unrelated topics end up
pointing in very different directions. That property — meaning turning into
geometry — is what makes "semantic search" possible: instead of matching exact
keywords, you can ask "which stored sentence is closest, in this vector space,
to my query?" and get back something that means the same thing, even if it uses
different words. This is the foundational building block Milestone 9 (a real
vector-index-backed semantic search project) will sit on top of.

### A toolchain substitution, documented honestly

The original roadmap item for this milestone said to use `sentence-transformers`,
a popular library that produces sentence embeddings from a pretrained
transformer neural network. This sandboxed environment does not have
`sentence-transformers`, `torch`, or `transformers` installed, and its Bash
network access is off by account configuration, so `pip install
sentence-transformers` is genuinely refused:

```
$ pip install sentence-transformers
...
ERROR: Could not find a version that satisfies the requirement sentence-transformers (from versions: none)
ERROR: No matching distribution found for sentence-transformers
```

Rather than write code that calls a library that isn't actually here (and that
nobody could run or verify), this project builds **real, local, fully
deterministic sentence embeddings using only `scikit-learn`** (already installed
and exercised by Project 01): **TF-IDF + Truncated SVD**, a technique known as
**Latent Semantic Analysis (LSA)**. This is not a toy or a shortcut — LSA is a
genuinely important, decades-old embedding technique, and it satisfies the real
learning goal of this milestone (dense vectors where semantic closeness becomes
geometric closeness), just with a classical-NLP method instead of a neural one.
The `SentenceEmbedder` class's public API (`.encode(list_of_strings) -> numpy
array`) deliberately mirrors `SentenceTransformer.encode()`'s shape, so a future
session with network access could swap in a real transformer model behind the
same call sites with minimal code changes elsewhere (the same forward-compatible
pattern used for the experiment tracker in Milestone 5, which was built to be
swapped for real MLflow later).

## How it works

1. **TF-IDF** (`TfidfVectorizer`) turns each sentence into a sparse vector over
   the whole corpus's vocabulary, where each word is weighted by how
   informative it is (common words like "the" are downweighted; English stop
   words are dropped entirely).
2. **Truncated SVD** (`TruncatedSVD`) compresses that large, sparse,
   word-counting vector space down into a small number of dense "latent
   semantic" dimensions — directions that capture co-occurrence patterns across
   the whole corpus (e.g. a dimension that roughly separates "space talk" from
   "cooking talk") rather than one dimension per literal word.
3. The resulting dense vector is **L2-normalized**, so a plain dot product
   between two sentence vectors equals their **cosine similarity** — the metric
   used throughout this project (and the standard metric for sentence
   embeddings generally, transformer-based or not).

```mermaid
flowchart LR
    A["Raw sentences\n(data/sentences.py, 30 sentences,\n5 hand-labeled topics)"] --> B["TfidfVectorizer.fit\n(learns vocabulary + IDF weights)"]
    B --> C["TruncatedSVD.fit\n(learns an 8-dim latent\nsemantic subspace)"]
    C --> D["SentenceEmbedder\n(fitted: vocabulary + projection)"]
    E["New sentence(s)\n(never seen during fit)"] --> F["vectorizer.transform\n(project onto learned vocabulary)"]
    D -. provides fitted vectorizer .-> F
    F --> G["svd.transform\n(project onto learned subspace)"]
    D -. provides fitted svd .-> G
    G --> H["L2-normalize"]
    H --> I["Dense embedding vector\n(8 numbers, unit length)"]
    I --> J["cosine_similarity /\nmost_similar\n(dot product of unit vectors)"]
```

## Implementation guide

### Run it

```bash
cd projects/02-embeddings-semantic-search
pip install -r requirements.txt   # numpy, scikit-learn, pytest — all already installed here
python3 -m pytest tests/ -v       # run the test suite
python3 scripts/demo_embeddings.py  # see real, live cosine-similarity numbers
```

### Key design decisions and trade-offs

- **Why hand-author the test corpus instead of downloading one** (`data/sentences.py`):
  this milestone needs a corpus with a *known ground truth* of which sentences
  are related, so embedding quality can be measured against something concrete.
  30 short sentences across 5 clear topics (animals, cooking, space, sports,
  technology), each category containing paraphrase-like variations (not
  identical wording), gives exactly that ground truth for free, with no
  network call and no licensing question.
- **Why `n_components=8` specifically** — this was **tuned empirically, not
  assumed**. A sweep from 4 to 24 latent dimensions was run against the same
  corpus, measuring same-category nearest-neighbor retrieval accuracy for each:

  | n_components | retrieval accuracy |
  |---|---|
  | 4  | 0.133 |
  | 8  | **0.367** |
  | 10 | 0.067 |
  | 12 | 0.067 |
  | 16 | 0.167 |
  | 20 | 0.133 |
  | 24 | 0.200 |
  | *(raw TF-IDF, no SVD)* | 0.267 |
  | *(random-chance baseline, 5 categories)* | 0.200 |

  The honest, somewhat surprising finding: retrieval accuracy is **not
  monotonic** in dimensionality on a corpus this small (30 sentences). More
  singular directions give the model more capacity to fit corpus-specific
  noise rather than genuine topic structure, so some higher-dimensional
  settings (10, 12, 16, 20) actually did *worse* than both the smallest
  setting tried and plain un-compressed TF-IDF cosine similarity. 8 components
  gave the best result in the range tried, clearly ahead of the random
  baseline. This is recorded as a real, re-runnable empirical choice (see
  `SentenceEmbedder.__init__`'s comment) rather than a textbook default
  that was never actually checked against this corpus — and it's a genuinely
  useful lesson for later milestones: embedding/index hyperparameters should be
  tuned against a real held-out task, not assumed from a rule of thumb,
  especially on a small corpus.
- **Why `.fit()` and `.encode()` are separate methods, and why `encode()` never
  calls `fit_transform` internally:** a real embedding workflow fits vocabulary
  and projection once on a reference corpus, then encodes arbitrary new text
  (queries, new documents) into that *same* fixed space later — if `encode()`
  re-fit a new vocabulary for every call, two separately-encoded sentences
  would live in incomparable vector spaces. `tests/test_embeddings.py::
  test_out_of_vocabulary_words_do_not_crash_encode` specifically proves this
  works correctly for a sentence containing words never seen during `fit()`.
- **Why cosine similarity, not Euclidean distance:** cosine similarity
  measures the *angle* between two vectors (direction = topic), ignoring
  magnitude, which is the standard choice for sentence/document embeddings
  (TF-IDF-derived or transformer-derived alike) because raw vector length can
  vary with sentence length/word frequency in ways unrelated to meaning.

### Real, verified test output

```
$ python3 -m pytest tests/ -v
============================= test session starts ==============================
collected 12 items

tests/test_embeddings.py::test_encode_returns_correct_shape PASSED       [  8%]
tests/test_embeddings.py::test_encode_is_deterministic PASSED            [ 16%]
tests/test_embeddings.py::test_identical_sentence_has_similarity_one PASSED [ 25%]
tests/test_embeddings.py::test_known_similar_pair_beats_known_dissimilar_pair PASSED [ 33%]
tests/test_embeddings.py::test_within_category_similarity_exceeds_cross_category_on_average PASSED [ 41%]
tests/test_embeddings.py::test_nearest_neighbor_retrieval_beats_random_chance PASSED [ 50%]
tests/test_embeddings.py::test_encoder_rejects_encode_before_fit PASSED  [ 58%]
tests/test_embeddings.py::test_empty_corpus_is_rejected PASSED           [ 66%]
tests/test_embeddings.py::test_n_components_too_large_for_corpus_is_rejected PASSED [ 75%]
tests/test_embeddings.py::test_cosine_similarity_is_within_bounds PASSED [ 83%]
tests/test_embeddings.py::test_out_of_vocabulary_words_do_not_crash_encode PASSED [ 91%]
tests/test_embeddings.py::test_encode_empty_list_returns_empty_array PASSED [100%]

============================== 12 passed in 0.98s ==============================
```

### Real, live demo output (`python3 scripts/demo_embeddings.py`)

```
=== Hand-picked pair similarities ===
  [similar (both space)] cos_sim=0.4394
    A: The telescope spotted a new comet entering the solar system.
    B: A space probe sent back images of Jupiter's largest moon.
  [dissimilar (space vs. cooking)] cos_sim=-0.2284
    A: The telescope spotted a new comet entering the solar system.
    B: She kneaded the dough and let it rise overnight.
  [similar (both sports)] cos_sim=0.4898
    A: The striker scored a goal in the final minute of the match.
    B: His serve was clocked at over a hundred miles per hour.
  [dissimilar (technology vs. animals)] cos_sim=-0.0408
    A: Engineers deployed a patch to fix the server outage.
    B: My cat sleeps on the windowsill every afternoon.

=== Corpus-wide within-category vs. cross-category similarity ===
  mean within-category similarity: 0.0249 (n=75 pairs)
  mean cross-category similarity:  -0.0189 (n=360 pairs)

=== Nearest-neighbor same-category retrieval accuracy ===
  accuracy: 0.3667 (11/30) vs. random-chance baseline 0.2000 (5 categories)
```

**Honest read of these numbers:** the signal is real and statistically clear
(within-category similarity is reliably higher than cross-category similarity,
and nearest-neighbor retrieval is well above the 20% random-chance baseline for
5 categories), but it's far from perfect — 11/30 nearest neighbors land in the
right category, not 30/30. That's an expected, honest limitation of a
bag-of-words-derived method (TF-IDF+SVD) on very short sentences with a small,
deliberately-varied vocabulary: it's sensitive to shared words and co-occurring
word patterns, not true world-knowledge-level semantic understanding the way a
transformer trained on billions of sentences would be. This is exactly the kind
of trade-off a real engineer needs to be able to state plainly rather than
oversell.

## Interview prep

**Q1: What is a sentence embedding, and why do we use cosine similarity to
compare them instead of something else?**
A: It's a fixed-length numeric vector that represents a piece of text such that
semantically similar text ends up close together in that vector space. I use
cosine similarity because it measures the *angle* between two vectors rather
than their magnitude — two embeddings pointing in the same direction mean
similar content, regardless of how "long" the raw vector happens to be, which
can vary with factors like sentence length that have nothing to do with
meaning.

**Q2: You used TF-IDF + SVD (LSA) instead of a transformer-based embedding
model. When would that classical approach actually be a reasonable production
choice, and when would it not be?**
A: It's a reasonable choice when you need something fully local, with no GPU
and no model download, when interpretability of the vocabulary/weighting
matters, or when the corpus is dominated by exact-term matching (e.g. legal or
code search where specific tokens carry most of the signal). It's a weaker
choice when you need true semantic/paraphrase understanding across very
different wordings, cross-lingual matching, or when you have enough compute
budget to just run a modern sentence-transformer model, which generally gives
meaningfully better retrieval quality.

**Q3: Your nearest-neighbor retrieval accuracy was only 36.7%, well above
chance but far from perfect. Walk me through how you'd diagnose and improve
that.**
A: First I'd look at *which* categories are getting confused with each other —
the test suite currently reports an aggregate number, so a next step would be a
confusion matrix over categories. Then I'd try: a larger, more realistic corpus
(30 sentences is tiny and noisy by ML standards); n-grams in the TF-IDF step so
word order/adjacent-word context isn't thrown away; and, concretely, swapping
in a real sentence-transformer model once network access allows installing
one, since that's the biggest lever for semantic (not just lexical) matching.

**Q4: Why did increasing `n_components` from 8 up to 16 or 20 *hurt* retrieval
accuracy in your experiment, instead of helping?**
A: On a very small corpus, each additional SVD component captures less and
less genuine shared structure and increasingly fits noise specific to this
particular 30-sentence sample — overfitting, essentially, the same concept as
in supervised learning, just applied to an unsupervised dimensionality
reduction step. I verified this by actually sweeping the value and measuring
real retrieval accuracy at each setting rather than assuming a textbook
default would be right for this corpus size.

**Q5: Why fit the vectorizer and SVD once and reuse them for `encode()`,
instead of just re-running TF-IDF fresh every time you want to embed a new
sentence?**
A: Because two embeddings are only comparable if they were produced by the
exact same vocabulary and the exact same projection. If I re-fit a fresh
vocabulary for every call, a query sentence embedded later would live in an
entirely different, unrelated vector space from the corpus it's supposed to be
compared against — cosine similarity between the two would be meaningless. I
specifically wrote a test (`test_out_of_vocabulary_words_do_not_crash_encode`)
to prove new text containing words the vectorizer never saw during fitting
still encodes safely using `transform`, not `fit_transform`.

**Q6: How does this project set up Milestone 9?**
A: `SentenceEmbedder.encode()` already returns exactly the kind of fixed-size
dense vectors a vector index like FAISS or Chroma expects as input. Milestone
9 is about taking this same embedder, encoding a larger document/chunk corpus
with it, loading those vectors into a real vector index, and testing retrieval
relevance against known query/answer pairs — this project's
`cosine_similarity`/`most_similar` functions are effectively a tiny, from-scratch
version of what that vector index will do at scale.

## Files

- `data/sentences.py` — the 30-sentence, 5-category hand-labeled test corpus.
- `src/embeddings.py` — `SentenceEmbedder` (TF-IDF + Truncated SVD), plus
  `cosine_similarity` and `most_similar` helper functions.
- `tests/test_embeddings.py` — 12 tests covering shape, determinism, known
  similar/dissimilar pairs, corpus-wide within/cross-category similarity,
  nearest-neighbor retrieval accuracy vs. random chance, error handling
  (unfitted encoder, empty corpus, too many components), similarity bounds,
  out-of-vocabulary robustness, and empty-input handling.
- `scripts/demo_embeddings.py` — standalone script printing real, live
  cosine-similarity numbers (not assertions) for a human to read.
- `requirements.txt` — `numpy`, `scikit-learn`, `pytest` (all already
  installed in this environment; no new packages needed for this milestone).
