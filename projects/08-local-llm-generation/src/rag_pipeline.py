"""Wires Milestone 17's real vector store + Milestone 8's real embedder to
this milestone's answer generator, giving a real (if minimal) end-to-end
retrieve -> generate path. This is deliberately *not* yet "Milestone 19: full
RAG pipeline" — this module exists to let Milestone 18 demonstrate and
evaluate real answer generation against real retrieved context today, while
leaving the dedicated end-to-end project (with its own tests or API surface
beyond what's needed here) for Milestone 19 to build out properly, the same
way Milestone 17 reused Milestone 16's chunker/loader and Milestone 8's
embedder unchanged rather than re-implementing them.

Cross-project import note: follows the exact flat-module-name
``sys.path``-insert convention `projects/07-vector-db-chunks/src/
index_pipeline.py` already documents in detail (why it's safe, and what
packaging collision it avoids) — see that file's docstring.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (_THIS_PROJECT_ROOT / "src", _M07_ROOT / "src", _M02_ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from answer_generator import ExtractiveAnswer, ExtractiveAnswerGenerator  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402


def retrieve(
    question: str,
    collection,
    embedder: SentenceEmbedder,
    n_results: int = 3,
) -> list[dict]:
    """Embed `question` with the same fitted embedder used to index the
    collection, query the Milestone 17 Chroma-like store, and return the
    results as plain dicts (`text`, `source`, `distance`) — the context-chunk
    shape `answer_generator.ExtractiveAnswerGenerator.generate()` expects."""
    query_vector = embedder.encode([question])
    results = collection.query(query_vector, n_results=n_results)[0]
    return [
        {
            "text": r.document,
            # Cite the human-readable document *title* (e.g. "What is
            # Overfitting"), not Milestone 16's `source` metadata field —
            # that field records where a document originated (every builtin
            # document shares the same value, "internal-notes"), which is
            # useless as a per-document citation and was a real bug caught
            # by this milestone's own tests (see PROGRESS.md): every
            # answer cited the same non-distinguishing string regardless of
            # which document actually supported it.
            "source": r.metadata.get("title", r.metadata.get("doc_id", "unknown")),
            "doc_id": r.metadata.get("doc_id"),
            "distance": r.distance,
        }
        for r in results
    ]


def answer_question(
    question: str,
    collection,
    embedder: SentenceEmbedder,
    generator: ExtractiveAnswerGenerator,
    n_results: int = 3,
) -> tuple[ExtractiveAnswer, list[dict]]:
    """Full retrieve -> generate call for one question. Returns the
    generated answer plus the raw context chunks it was grounded in (useful
    for evaluation/debugging — callers can check the answer's claims against
    exactly what was retrieved)."""
    context_chunks = retrieve(question, collection, embedder, n_results=n_results)
    answer = generator.generate(question, context_chunks)
    return answer, context_chunks
