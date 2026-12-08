"""
Local vector index — Milestone 9.

**Toolchain substitution, documented honestly (same discipline as Milestones
3-5 and 8):** the roadmap specifies FAISS or Chroma for the vector index.
Neither is installed in this environment, and this account's Bash network
access is off, so installing either is genuinely refused:

    $ pip install faiss-cpu
    ERROR: Could not find a version that satisfies the requirement faiss-cpu
    (NameResolutionError: Failed to resolve 'pypi.org' ...)

Rather than write code against a library that isn't actually here, this
module builds a real, from-scratch local vector index using only `numpy`
(already installed): exact brute-force nearest-neighbor search over
L2-normalized embeddings via a single matrix-vector product, which is
mathematically exactly what FAISS's `IndexFlatIP` (inner product on
normalized vectors = cosine similarity) computes — the difference is FAISS
adds highly optimized C++/SIMD execution and optional approximate indexes
(IVF, HNSW) for scaling to millions of vectors, neither of which this small
(60-document) corpus needs. `VectorIndex`'s public API (`add`, `search`,
`save`, `load`) deliberately mirrors the shape of a FAISS/Chroma collection
so a future session with network access could swap in a real
`faiss.IndexFlatIP` or a `chromadb.Collection` behind these same call sites
with minimal disruption elsewhere — the same forward-compatible pattern used
for the experiment tracker in Milestone 5 and the embedder in Milestone 8.

This module intentionally knows nothing about sentence embeddings or
TF-IDF/SVD — it only stores and searches over vectors + metadata, exactly
the separation of concerns a real vector database gives you (the embedding
model and the index are two different, swappable pieces). `search_engine.py`
wires this module together with Milestone 8's `SentenceEmbedder`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np


class IndexEmptyError(RuntimeError):
    """Raised when .search() is called on an index with no vectors added."""


class DimensionMismatchError(ValueError):
    """Raised when a vector's dimensionality doesn't match the index's."""


@dataclass(frozen=True)
class SearchResult:
    doc_id: str
    score: float
    metadata: dict


class VectorIndex:
    """
    A flat (brute-force), exact nearest-neighbor vector index over
    L2-normalized embeddings, using cosine similarity (equivalently, inner
    product, since vectors are unit-length).

    Vectors are stored in a single `(n, dim)` numpy array that grows as
    `add()` is called, alongside parallel lists of document IDs and
    arbitrary JSON-serializable metadata dicts — the same three things a
    real vector database collection stores per record.
    """

    def __init__(self, dim: int) -> None:
        if dim < 1:
            raise ValueError("dim must be >= 1")
        self.dim = dim
        self._vectors = np.zeros((0, dim), dtype=np.float64)
        self._doc_ids: list[str] = []
        self._metadata: list[dict] = []

    def __len__(self) -> int:
        return len(self._doc_ids)

    def add(self, doc_ids: list[str], vectors: np.ndarray, metadata: list[dict] | None = None) -> None:
        """
        Add a batch of vectors to the index. Vectors are expected to already
        be L2-normalized (as `SentenceEmbedder.encode()` returns); this is
        checked, not silently re-normalized, so a caller passing raw vectors
        by mistake gets a clear error rather than silently-wrong scores.
        """
        vectors = np.asarray(vectors, dtype=np.float64)
        if vectors.ndim != 2:
            raise ValueError(f"vectors must be 2-D (n, dim); got shape {vectors.shape}")
        if vectors.shape[1] != self.dim:
            raise DimensionMismatchError(
                f"expected vectors of dimension {self.dim}, got {vectors.shape[1]}"
            )
        if len(doc_ids) != vectors.shape[0]:
            raise ValueError(
                f"doc_ids length ({len(doc_ids)}) must match number of vectors ({vectors.shape[0]})"
            )
        if len(set(doc_ids) & set(self._doc_ids)) > 0:
            dupes = set(doc_ids) & set(self._doc_ids)
            raise ValueError(f"duplicate doc_id(s) already in index: {sorted(dupes)}")
        norms = np.linalg.norm(vectors, axis=1)
        if not np.allclose(norms, 1.0, atol=1e-6):
            bad = np.where(~np.isclose(norms, 1.0, atol=1e-6))[0].tolist()
            raise ValueError(
                f"vectors at positions {bad} are not L2-normalized (norm != 1.0); "
                "normalize before adding, e.g. with sklearn.preprocessing.normalize"
            )
        if metadata is None:
            metadata = [{} for _ in doc_ids]
        elif len(metadata) != len(doc_ids):
            raise ValueError("metadata length must match doc_ids length")

        self._vectors = np.vstack([self._vectors, vectors])
        self._doc_ids.extend(doc_ids)
        self._metadata.extend(metadata)

    def search(self, query_vector: np.ndarray, top_k: int = 5) -> list[SearchResult]:
        """
        Return the top_k documents most similar to query_vector, ranked by
        cosine similarity (highest first). Assumes query_vector is already
        L2-normalized (true of `SentenceEmbedder.encode()` output).
        """
        if len(self) == 0:
            raise IndexEmptyError("cannot search an empty index; call .add() first")
        query_vector = np.asarray(query_vector, dtype=np.float64).reshape(-1)
        if query_vector.shape[0] != self.dim:
            raise DimensionMismatchError(
                f"expected query vector of dimension {self.dim}, got {query_vector.shape[0]}"
            )
        top_k = min(top_k, len(self))
        scores = self._vectors @ query_vector  # inner product == cosine sim (unit vectors)
        order = np.argsort(-scores)[:top_k]
        return [
            SearchResult(
                doc_id=self._doc_ids[i],
                score=float(scores[i]),
                metadata=self._metadata[i],
            )
            for i in order
        ]

    def save(self, directory: str | Path) -> None:
        """Persist the index to disk: vectors as .npy, ids/metadata as JSON."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        np.save(directory / "vectors.npy", self._vectors)
        with open(directory / "manifest.json", "w") as f:
            json.dump(
                {"dim": self.dim, "doc_ids": self._doc_ids, "metadata": self._metadata},
                f,
                indent=2,
            )

    @classmethod
    def load(cls, directory: str | Path) -> "VectorIndex":
        directory = Path(directory)
        with open(directory / "manifest.json") as f:
            manifest = json.load(f)
        index = cls(dim=manifest["dim"])
        vectors = np.load(directory / "vectors.npy")
        if vectors.shape[0] > 0:
            index.add(manifest["doc_ids"], vectors, manifest["metadata"])
        return index
