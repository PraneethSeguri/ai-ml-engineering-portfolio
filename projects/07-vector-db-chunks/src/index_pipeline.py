"""Builds the Milestone 17 vector index on top of Milestone 16's real
chunking pipeline and Milestone 8's real embedder — deliberately reusing
both unchanged rather than re-implementing either a third time.

**Why cross-project import is safe here (unlike Milestone 15's capstone):**
Milestone 15's capstone hit a real `ModuleNotFoundError` importing two
sibling projects in one process because both defined a *package* literally
named ``src`` (Python's module cache is keyed by dotted name, so the second
``import src.whatever`` resolved against the first project's already-cached
``src`` package). This project avoids that the same way every one of this
repo's existing projects already imports its own code: each project's
``src``/``data`` directory is added to ``sys.path`` and modules are imported
by their own flat top-level name (``chunker``, ``loader``, ``embeddings``),
never as ``import src.chunker``. As long as two projects never define a
*module* with the same flat name, there's no collision — and they don't
here (``chunker``/``loader``/``corpus`` from Milestone 16,
``embeddings`` from Milestone 8, ``chroma_store`` from this project).
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M16_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (
    _THIS_PROJECT_ROOT / "src",
    _M16_ROOT / "src",
    _M16_ROOT / "data",
    _M02_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chunker import Chunk, chunk_by_sentences  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402
from loader import load_builtin_corpus  # noqa: E402

COLLECTION_NAME = "doc_chunks"
DEFAULT_MAX_CHARS = 400
DEFAULT_OVERLAP_SENTENCES = 1


def build_chunks(
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_sentences: int = DEFAULT_OVERLAP_SENTENCES,
) -> list[Chunk]:
    """Load Milestone 16's real built-in 5-document corpus and chunk it with
    the sentence-aware strategy.

    Sentence-aware (not fixed-size) chunking is used for the vector index
    deliberately, not arbitrarily: it never splits a sentence across two
    chunks, so every chunk is a coherent, complete unit of meaning to embed
    — exactly what a dense embedding model needs to produce a precise vector
    (embedding half of a sentence produces a vector for a sentence fragment,
    not a sentence). Milestone 28's planned vector-DB deep dive is where the
    fixed-size-vs-sentence-aware retrieval-quality trade-off gets compared
    with real numbers for both strategies; this milestone commits to the
    stronger-by-design strategy for the index that Milestones 18-30 will
    actually build on.
    """
    documents = load_builtin_corpus()
    chunks: list[Chunk] = []
    for document in documents:
        chunks.extend(
            chunk_by_sentences(
                document, max_chars=max_chars, overlap_sentences=overlap_sentences
            )
        )
    return chunks


def fit_embedder(chunks: list[Chunk], n_components: int) -> SentenceEmbedder:
    """Fit a fresh `SentenceEmbedder` on the chunk texts themselves (not
    Milestone 8's original 30-sentence demo corpus) — the embedding
    vocabulary and semantic subspace should be learned from the actual text
    being indexed, the same principle Milestone 8's own embedder already
    follows (`fit()` on a reference corpus, `encode()` to project new
    text)."""
    embedder = SentenceEmbedder(n_components=n_components)
    embedder.fit([c.text for c in chunks])
    return embedder


def populate_collection(client, chunks: list[Chunk], embedder: SentenceEmbedder):
    """Embed every chunk and add it to (or re-create) the Chroma-like
    collection. Returns the populated `Collection`."""
    client.delete_collection(COLLECTION_NAME)
    vectors = embedder.encode([c.text for c in chunks])
    collection = client.get_or_create_collection(COLLECTION_NAME, dim=vectors.shape[1])
    collection.add(
        ids=[c.chunk_id for c in chunks],
        embeddings=vectors,
        documents=[c.text for c in chunks],
        metadatas=[
            {
                "doc_id": c.doc_id,
                "title": c.title,
                "source": c.source,
                "chunk_index": c.chunk_index,
                "start_char": c.start_char,
                "end_char": c.end_char,
                "strategy": c.strategy,
            }
            for c in chunks
        ],
    )
    return collection
