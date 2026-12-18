"""
Local sentence embeddings — Milestone 8.

**Toolchain substitution, documented honestly (same discipline as Milestones 3-5):**
the roadmap specifies `sentence-transformers` (a transformer-based sentence-embedding
library). This environment has no `sentence-transformers`, `torch`, or `transformers`
installed, and this account's Bash network access is off, so `pip install
sentence-transformers` is genuinely refused (confirmed: DNS resolution to pypi.org
fails). Rather than describe transformer embeddings that can't be run and verified
here, this module builds real, local, dependency-light sentence embeddings using
only `scikit-learn` (already installed and exercised by Project 01): **TF-IDF +
Truncated SVD**, i.e. classic Latent Semantic Analysis (LSA).

This is not a toy stand-in — LSA is a real, historically important embedding
technique (it predates transformer-based sentence embeddings by decades and is
still used today for lightweight, fully local semantic search) and it satisfies
the actual learning goal of Milestone 8: produce fixed-size dense vectors for
sentences such that semantically similar sentences land close together (high
cosine similarity) and dissimilar sentences land far apart (low cosine
similarity). The `SentenceEmbedder` class below exposes an `encode()` method with
the same basic shape as `sentence_transformers.SentenceTransformer.encode()`
(a list of strings in, an `(n, dim)` numpy array out), so a future session with
network access could swap in a real `sentence-transformers` model behind the same
call sites with minimal disruption, the same forward-compatible pattern used for
the experiment tracker in Milestone 5.
"""

from __future__ import annotations

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize


class EmbedderNotFittedError(RuntimeError):
    """Raised when .encode() is called before .fit()."""


class SentenceEmbedder:
    """
    TF-IDF + Truncated SVD (LSA) sentence embedder.

    fit(corpus) learns a vocabulary (via TF-IDF) and a low-rank semantic subspace
    (via SVD) from a reference corpus. encode(sentences) then projects any list of
    sentences — including ones never seen during fit — into that fixed-size
    dense vector space using the already-learned vocabulary and projection
    (`TfidfVectorizer.transform` / `TruncatedSVD.transform`, never `fit_transform`
    on new data), so embeddings of new text are directly comparable to embeddings
    of the training corpus. Output vectors are L2-normalized, so a plain dot
    product between two embeddings equals cosine similarity.
    """

    def __init__(self, n_components: int = 8, random_state: int = 42) -> None:
        # n_components=8 is an empirical choice for this project's small (30-sentence)
        # demo corpus, not an LSA rule of thumb: a sweep from 4 to 24 components
        # (see PROGRESS.md / the project README) showed nearest-neighbor retrieval
        # accuracy is *not* monotonic in dimensionality here — more singular
        # directions means more capacity to fit corpus-specific noise on a corpus
        # this small, and 8 components gave the best same-category retrieval
        # accuracy of the range tried, clearly ahead of both the random baseline
        # and raw (non-SVD) TF-IDF cosine similarity. A larger corpus would likely
        # want a larger n_components; this is documented as a real, re-runnable
        # finding, not a fixed universal default.
        if n_components < 1:
            raise ValueError("n_components must be >= 1")
        self.n_components = n_components
        self.random_state = random_state
        self._vectorizer = TfidfVectorizer(lowercase=True, stop_words="english")
        self._svd = TruncatedSVD(n_components=n_components, random_state=random_state)
        self._is_fitted = False

    def fit(self, corpus: list[str]) -> SentenceEmbedder:
        if len(corpus) == 0:
            raise ValueError("corpus must contain at least one sentence")
        max_components = min(len(corpus) - 1, self._vocab_upper_bound(corpus))
        if self.n_components > max_components:
            raise ValueError(
                f"n_components={self.n_components} is too large for a corpus of "
                f"{len(corpus)} sentences; must be <= {max_components}"
            )
        tfidf_matrix = self._vectorizer.fit_transform(corpus)
        self._svd.fit(tfidf_matrix)
        self._is_fitted = True
        return self

    def encode(self, sentences: list[str]) -> np.ndarray:
        if not self._is_fitted:
            raise EmbedderNotFittedError("call .fit(corpus) before .encode(...)")
        if len(sentences) == 0:
            return np.zeros((0, self.n_components), dtype=np.float64)
        tfidf_matrix = self._vectorizer.transform(sentences)
        dense = self._svd.transform(tfidf_matrix)
        return normalize(dense, norm="l2", axis=1)

    def vocabulary(self) -> set[str]:
        """Return the set of terms the fitted `TfidfVectorizer` actually
        learned from the training corpus (post-lowercasing, post-stopword-
        removal). Added for Milestone 29's corpus-vocabulary guardrail,
        which needs to tell "this question uses words the index has never
        seen" apart from "this question's words are known but happen to
        land far away in embedding space" -- two different failure modes
        that a single cosine-similarity threshold can't distinguish (see
        `projects/18-rag-guardrails/README.md` for the real example that
        motivated this: a short out-of-domain query scored a *high*
        similarity against an unrelated chunk purely from this embedder's
        low-rank SVD geometry, not from any real semantic match).
        Read-only: callers get a copy, not the vectorizer's own dict, so
        they can't mutate fitted state.
        """
        if not self._is_fitted:
            raise EmbedderNotFittedError("call .fit(corpus) before .vocabulary()")
        return set(self._vectorizer.vocabulary_.keys())

    @staticmethod
    def _vocab_upper_bound(corpus: list[str]) -> int:
        # A quick, cheap upper bound so fit() can raise a clear error before ever
        # calling TruncatedSVD (which raises a much less readable message itself
        # when n_components exceeds min(n_samples, n_features)).
        vocab = set()
        for sentence in corpus:
            vocab.update(sentence.lower().split())
        return max(len(vocab), 1)


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity between two 1-D embedding vectors."""
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def most_similar(
    query_embedding: np.ndarray,
    corpus_embeddings: np.ndarray,
    top_k: int = 1,
    exclude_index: int | None = None,
) -> list[tuple[int, float]]:
    """
    Return the (index, cosine_similarity) of the top_k most similar rows in
    corpus_embeddings to query_embedding, optionally excluding one index (e.g. a
    sentence's own position in the corpus, so it can't match itself).
    """
    sims = corpus_embeddings @ np.asarray(query_embedding, dtype=np.float64)
    order = np.argsort(-sims)
    results: list[tuple[int, float]] = []
    for idx in order:
        if exclude_index is not None and idx == exclude_index:
            continue
        results.append((int(idx), float(sims[idx])))
        if len(results) >= top_k:
            break
    return results
