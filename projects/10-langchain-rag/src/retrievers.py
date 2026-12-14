"""A real `langchain_core.retrievers.BaseRetriever`-shaped wrapper around
Milestone 17's existing, already-tested `ChromaLikeClient`/`Collection`
vector store and Milestone 8's embedder.

Real LangChain's `BaseRetriever` exposes two call shapes that must agree:
the legacy-but-still-widely-used `get_relevant_documents(query: str)` method,
and the modern `Runnable` entry point `invoke(query: str)` (real LangChain's
own `BaseRetriever.invoke()` just calls `get_relevant_documents()`
internally). Both return `list[Document]`. This module reimplements that
exact dual shape -- not just whichever one this project's own chain happens
to call -- because a retriever being swappable into *any* real LCEL chain
(not only this project's) is the actual point of matching the interface.

This retriever does not reimplement vector search -- it is intentionally a
thin adapter. The real work (cosine-distance nearest-neighbor search over a
persistent SQLite-backed collection) is Milestone 17's `ChromaLikeClient`,
reused completely unchanged, matching this whole program's standing
discipline of composing already-tested components rather than rewriting
them under a new name for each new milestone's API shape.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (_M07_ROOT / "src", _M02_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chroma_store import Collection  # noqa: E402
from documents import Document  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402
from runnables import Runnable  # noqa: E402

DEFAULT_K = 3


class ChromaLikeRetriever(Runnable[str, list]):
    """Wraps a Milestone 17 `Collection` + fitted Milestone 8
    `SentenceEmbedder` behind the real LangChain `BaseRetriever` call shape.
    """

    def __init__(self, collection: Collection, embedder: SentenceEmbedder, *, k: int = DEFAULT_K) -> None:
        self._collection = collection
        self._embedder = embedder
        self.k = k

    def get_relevant_documents(self, query: str) -> list[Document]:
        if not query or not query.strip():
            raise ValueError("query must not be empty")
        query_vector = self._embedder.encode([query])
        results = self._collection.query(query_vector, n_results=self.k)[0]
        return [
            Document(
                page_content=r.document,
                metadata={
                    **r.metadata,
                    "distance": r.distance,
                    # Milestone 18's real citation-bug fix: cite the
                    # document's `title`, never Milestone 16's shared
                    # `source` field. Preserved here unchanged.
                    "citation": r.metadata.get("title", r.metadata.get("doc_id", "unknown")),
                },
            )
            for r in results
        ]

    def invoke(self, input: str) -> list[Document]:  # noqa: A002 - real LangChain param name
        """The real `Runnable` entry point -- matches real LangChain's own
        `BaseRetriever.invoke()`, which is a thin call to
        `get_relevant_documents()`."""
        return self.get_relevant_documents(input)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"ChromaLikeRetriever(k={self.k})"


def format_docs(docs: list[Document]) -> str:
    """A real, extremely common piece of LCEL glue code: nearly every public
    LangChain RAG tutorial defines exactly this `format_docs` helper to turn
    a `list[Document]` into one joined context string for a prompt
    template's `{context}` variable. Reused here verbatim rather than
    renamed, because that *is* the real, idiomatic LangChain pattern this
    milestone is reproducing."""
    return "\n\n".join(f"[{d.metadata.get('citation', 'unknown')}] {d.page_content}" for d in docs)


__all__ = ["ChromaLikeRetriever", "format_docs", "DEFAULT_K"]
