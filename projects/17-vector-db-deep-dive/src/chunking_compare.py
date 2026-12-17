"""Milestone 28, second half of the "deep dive": the fixed-size-vs-
sentence-aware chunking comparison that Milestone 17's README
(``projects/07-vector-db-chunks/README.md``) explicitly deferred to this
milestone ("Milestone 28's planned 'vector DB deep dive' is explicitly
where fixed-size-vs-sentence-aware retrieval quality gets compared with
real numbers for *both* strategies").

Builds **two separate indexes** over the same 5-document corpus — one from
``chunk_by_sentences`` (what every downstream RAG milestone, 18-27,
actually uses), one from ``chunk_fixed_size`` (the strategy Milestone 17
chose *not* to index, on a reasoned-but-until-now-unverified prediction) —
each with its own freshly-fit embedder (the embedding vocabulary must be
learned from the chunks it will represent, same principle as
``index_pipeline.fit_embedder``), and scores both against the identical
16-query hand-labeled eval set using Milestone 17's real evaluation
harness. This either confirms or falsifies Milestone 17's prediction with
real numbers instead of leaving it as an untested assumption.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M06_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (
    _M06_ROOT / "src",
    _M06_ROOT / "data",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
    _M02_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chroma_store import ChromaLikeClient  # noqa: E402
from chunker import chunk_by_sentences, chunk_fixed_size  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from evaluation import AggregateEvalResult, aggregate, evaluate_query  # noqa: E402
from loader import load_builtin_corpus  # noqa: E402

DEFAULT_N_COMPONENTS = 16
DEFAULT_TOP_K = 3
DEFAULT_FIXED_CHUNK_SIZE = 400
DEFAULT_FIXED_OVERLAP = 80
DEFAULT_SENTENCE_MAX_CHARS = 400
DEFAULT_SENTENCE_OVERLAP = 1


def build_sentence_aware_chunks(
    max_chars: int = DEFAULT_SENTENCE_MAX_CHARS, overlap_sentences: int = DEFAULT_SENTENCE_OVERLAP
):
    documents = load_builtin_corpus()
    chunks = []
    for document in documents:
        chunks.extend(chunk_by_sentences(document, max_chars=max_chars, overlap_sentences=overlap_sentences))
    return chunks


def build_fixed_size_chunks(
    chunk_size: int = DEFAULT_FIXED_CHUNK_SIZE, overlap: int = DEFAULT_FIXED_OVERLAP
):
    documents = load_builtin_corpus()
    chunks = []
    for document in documents:
        chunks.extend(chunk_fixed_size(document, chunk_size=chunk_size, overlap=overlap))
    return chunks


def index_and_evaluate(chunks, n_components: int = DEFAULT_N_COMPONENTS, top_k: int = DEFAULT_TOP_K) -> dict:
    """Fits a fresh embedder on ``chunks``, indexes them in a fresh
    Chroma-like in-memory-backed collection (``:memory:``-equivalent — a
    throwaway SQLite file, deleted after use), queries every hand-labeled
    eval question, and returns both the aggregate IR metrics and the raw
    per-document chunk-count/length stats that explain *why* any quality
    difference shows up."""
    embedder = SentenceEmbedder(n_components=n_components)
    embedder.fit([c.text for c in chunks])
    vectors = embedder.encode([c.text for c in chunks])

    db_path = _THIS_PROJECT_ROOT / "reports" / f"_tmp_chunking_compare_{chunks[0].strategy}.sqlite3"
    if db_path.exists():
        db_path.unlink()
    client = ChromaLikeClient(str(db_path))
    collection = client.get_or_create_collection("chunks", dim=vectors.shape[1])
    collection.add(
        ids=[c.chunk_id for c in chunks],
        embeddings=vectors,
        documents=[c.text for c in chunks],
        metadatas=[{"doc_id": c.doc_id, "strategy": c.strategy} for c in chunks],
    )

    results = []
    for eq in EVAL_QUERIES:
        qvec = embedder.encode([eq.query])[0]
        rows = collection.query(qvec, n_results=top_k)[0]
        results.append(
            evaluate_query(
                query=eq.query,
                relevant_doc_ids=eq.relevant_doc_ids,
                retrieved_doc_ids=[r.metadata["doc_id"] for r in rows],
                retrieved_chunk_ids=[r.id for r in rows],
            )
        )
    agg = aggregate(results)
    client.close()
    db_path.unlink(missing_ok=True)

    lengths = np.array([len(c.text) for c in chunks])
    return {
        "strategy": chunks[0].strategy,
        "num_chunks": len(chunks),
        "mean_chunk_chars": float(lengths.mean()),
        "min_chunk_chars": int(lengths.min()),
        "max_chunk_chars": int(lengths.max()),
        "eval": _agg_to_dict(agg),
    }


def _agg_to_dict(agg: AggregateEvalResult) -> dict:
    return {
        "num_queries": agg.num_queries,
        "hit_rate_at_1": agg.hit_rate_at_1,
        "mean_precision_at_k": agg.mean_precision_at_k,
        "mean_recall_at_k": agg.mean_recall_at_k,
        "mean_reciprocal_rank": agg.mean_reciprocal_rank,
    }


def run_chunking_comparison(n_components: int = DEFAULT_N_COMPONENTS, top_k: int = DEFAULT_TOP_K) -> dict:
    sentence_chunks = build_sentence_aware_chunks()
    fixed_chunks = build_fixed_size_chunks()
    sentence_result = index_and_evaluate(sentence_chunks, n_components=n_components, top_k=top_k)
    fixed_result = index_and_evaluate(fixed_chunks, n_components=n_components, top_k=top_k)
    return {
        "top_k": top_k,
        "sentence_aware": sentence_result,
        "fixed_size": fixed_result,
    }
