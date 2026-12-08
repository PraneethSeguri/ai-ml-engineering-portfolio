"""
Semantic search engine — Milestone 9.

Ties Milestone 8's local sentence embedder (`SentenceEmbedder`, TF-IDF + SVD)
together with this milestone's local vector index (`VectorIndex`, brute-force
cosine similarity) into one `SemanticSearchEngine` with the same basic shape
a real embeddings-model + vector-database stack would have: `index(documents)`
builds the index once, then `search(query, top_k)` answers any number of
queries against it, including queries whose exact words never appeared in
the indexed documents — the whole point of *semantic* (meaning-based) search
versus keyword matching.

This module reuses Project 02's `SentenceEmbedder` directly (via a small
`sys.path` addition to its sibling project directory) rather than copying the
code, so there is exactly one implementation of the embedding model shared
by both milestones — the same principle Milestone 3's service reused
Milestone 2's trained model instead of retraining it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

# Reuse Milestone 8's embedder from the sibling project instead of duplicating it.
_PROJECT_02_SRC = Path(__file__).resolve().parents[2] / "02-embeddings-semantic-search" / "src"
if str(_PROJECT_02_SRC) not in sys.path:
    sys.path.insert(0, str(_PROJECT_02_SRC))

from embeddings import SentenceEmbedder  # noqa: E402  (path setup must precede this)

from vector_index import SearchResult, VectorIndex  # noqa: E402


class SemanticSearchEngine:
    """
    A semantic search engine: fit an embedder on a document corpus, index
    every document's embedding, then answer free-text queries by embedding
    the query with the *same fitted* embedder and doing nearest-neighbor
    search in the index.
    """

    def __init__(self, n_components: int = 16, random_state: int = 42) -> None:
        self._embedder = SentenceEmbedder(n_components=n_components, random_state=random_state)
        self._index: VectorIndex | None = None
        self._doc_ids: list[str] = []
        self._texts: dict[str, str] = {}

    @property
    def is_indexed(self) -> bool:
        return self._index is not None

    def index_documents(self, doc_ids: list[str], texts: list[str], metadata: list[dict] | None = None) -> None:
        """
        Fit the embedder on `texts` (the whole corpus, so the TF-IDF
        vocabulary and SVD subspace reflect this corpus's real vocabulary),
        then embed and add every document to a fresh vector index.
        """
        if len(doc_ids) != len(texts):
            raise ValueError("doc_ids and texts must be the same length")
        if len(doc_ids) != len(set(doc_ids)):
            raise ValueError("doc_ids must be unique")

        self._embedder.fit(texts)
        vectors = self._embedder.encode(texts)
        self._index = VectorIndex(dim=vectors.shape[1])
        self._index.add(doc_ids, vectors, metadata)
        self._doc_ids = list(doc_ids)
        self._texts = dict(zip(doc_ids, texts))

    def search(self, query: str, top_k: int = 5) -> list[SearchResult]:
        if self._index is None:
            raise RuntimeError("call .index_documents(...) before .search(...)")
        query_vector = self._embedder.encode([query])[0]
        return self._index.search(query_vector, top_k=top_k)

    def text_for(self, doc_id: str) -> str:
        return self._texts[doc_id]
