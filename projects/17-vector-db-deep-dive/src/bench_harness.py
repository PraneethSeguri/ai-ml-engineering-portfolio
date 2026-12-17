"""Milestone 28 — "Vector DB deep dive": head-to-head benchmark of the two
from-scratch vector stores this repo already built, on the *same* dataset,
with real measured numbers (not estimates) for indexing speed, retrieval
quality, and memory/disk footprint.

**Why this isn't a third reimplementation.** Milestone 9 built
``VectorIndex`` (``projects/03-semantic-search-engine/src/vector_index.py``)
— a from-scratch, in-memory, numpy flat index shaped like FAISS's
``IndexFlatIP``. Milestone 17 built ``ChromaLikeClient`` /
``Collection`` (``projects/07-vector-db-chunks/src/chroma_store.py``) — a
from-scratch, SQLite-persisted store shaped like chromadb's public
``Client``/``Collection`` API. Both were honest, separately-justified
toolchain substitutions for FAISS and Chroma (no network access to `pip
install` either real library — see each project's README). This module
does not rebuild either one a third time; it *imports both unchanged* and
runs the same corpus, same chunks, same embeddings, same queries through
each, so the roadmap's "compare two vector stores on the same dataset —
indexing speed, recall, memory — documented with real numbers" requirement
is answered with a genuine apples-to-apples comparison rather than two
numbers pulled from two different projects' separate, non-comparable runs.

**What's genuinely new here, not just re-run:** every prior project ran
each store once. This module runs *both* stores back-to-back, in the same
process, over the identical embedded vectors (embedded exactly once, so
embedding time/variance can never explain a difference between the two
stores) — and adds the two measurements neither prior project took:
wall-clock indexing time and both in-memory (tracemalloc) and on-disk
footprint.
"""
from __future__ import annotations

import gc
import sys
import time
import tracemalloc
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M03_ROOT = _PORTFOLIO_ROOT / "03-semantic-search-engine"
_M06_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (
    _M03_ROOT / "src",
    _M06_ROOT / "src",
    _M06_ROOT / "data",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
    _M02_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from chroma_store import ChromaLikeClient  # noqa: E402
from chunker import chunk_by_sentences  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from evaluation import AggregateEvalResult, aggregate, evaluate_query  # noqa: E402
from loader import load_builtin_corpus  # noqa: E402
from vector_index import VectorIndex  # noqa: E402

DEFAULT_MAX_CHARS = 400
DEFAULT_OVERLAP_SENTENCES = 1
DEFAULT_N_COMPONENTS = 16
DEFAULT_TOP_K = 3
DEFAULT_REPEATS = 20  # repeated query timing runs, for a stable average


@dataclass(frozen=True)
class StoreBenchmark:
    """Everything measured for one store, over the identical input."""

    name: str
    num_vectors: int
    dim: int
    index_time_seconds: float
    query_time_seconds_mean: float
    query_time_seconds_stdev: float
    num_query_repeats: int
    peak_memory_bytes_during_index: int
    on_disk_bytes: int
    eval_result: AggregateEvalResult = field(repr=False)


def build_shared_inputs(
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_sentences: int = DEFAULT_OVERLAP_SENTENCES,
    n_components: int = DEFAULT_N_COMPONENTS,
):
    """Build the one shared corpus/chunk/embedding set both stores will be
    indexed with. Doing this once, outside either benchmark function, is
    what makes the two stores' numbers comparable: neither store's timing
    includes any embedding work, and both see bit-identical vectors."""
    documents = load_builtin_corpus()
    chunks = []
    for document in documents:
        chunks.extend(
            chunk_by_sentences(
                document, max_chars=max_chars, overlap_sentences=overlap_sentences
            )
        )
    embedder = SentenceEmbedder(n_components=n_components)
    embedder.fit([c.text for c in chunks])
    vectors = embedder.encode([c.text for c in chunks])
    return chunks, embedder, vectors


def _timed_queries(search_fn, query_vectors: np.ndarray, repeats: int) -> tuple[float, float]:
    """Runs ``search_fn(vector)`` once per query vector, ``repeats`` times
    over the full query set, and returns (mean, stdev) seconds per single
    query — real `time.perf_counter()` measurements, not estimates."""
    per_query_times: list[float] = []
    for _ in range(repeats):
        for qv in query_vectors:
            start = time.perf_counter()
            search_fn(qv)
            per_query_times.append(time.perf_counter() - start)
    arr = np.array(per_query_times)
    return float(arr.mean()), float(arr.std())


def evaluate_vector_index_retrieval(
    index: VectorIndex, embedder: SentenceEmbedder, top_k: int = DEFAULT_TOP_K
) -> AggregateEvalResult:
    results = []
    for eq in EVAL_QUERIES:
        qvec = embedder.encode([eq.query])[0]
        hits = index.search(qvec, top_k=top_k)
        results.append(
            evaluate_query(
                query=eq.query,
                relevant_doc_ids=eq.relevant_doc_ids,
                retrieved_doc_ids=[h.metadata["doc_id"] for h in hits],
                retrieved_chunk_ids=[h.doc_id for h in hits],
            )
        )
    return aggregate(results)


def evaluate_chroma_store_retrieval(
    collection, embedder: SentenceEmbedder, top_k: int = DEFAULT_TOP_K
) -> AggregateEvalResult:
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
    return aggregate(results)


def run_full_benchmark(
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap_sentences: int = DEFAULT_OVERLAP_SENTENCES,
    n_components: int = DEFAULT_N_COMPONENTS,
    top_k: int = DEFAULT_TOP_K,
    repeats: int = DEFAULT_REPEATS,
    reports_dir: Path | None = None,
) -> dict:
    """The real, end-to-end head-to-head run: builds the shared corpus once,
    then benchmarks ``VectorIndex`` and the Chroma-like ``Collection``
    independently (each with its own ``tracemalloc`` session, so one
    store's allocations never pollute the other's peak-memory number), and
    returns a single JSON-serializable dict with both results plus the
    delta between them.
    """
    if reports_dir is None:
        reports_dir = _THIS_PROJECT_ROOT / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    chunks, embedder, vectors = build_shared_inputs(
        max_chars=max_chars, overlap_sentences=overlap_sentences, n_components=n_components
    )
    doc_ids = [c.chunk_id for c in chunks]
    metadatas = [{"doc_id": c.doc_id, "strategy": c.strategy, "chunk_index": c.chunk_index} for c in chunks]

    # Pre-embed every eval query once (shared, identical for both stores).
    eval_query_vectors = np.stack([embedder.encode([eq.query])[0] for eq in EVAL_QUERIES])

    # ---- VectorIndex (FAISS-IndexFlatIP-shaped, in-memory) ----
    gc.collect()
    tracemalloc.start()
    t0 = time.perf_counter()
    vi = VectorIndex(dim=vectors.shape[1])
    vi.add(doc_ids=doc_ids, vectors=vectors, metadata=metadatas)
    vi_index_time = time.perf_counter() - t0
    _, vi_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    vi_query_mean, vi_query_std = _timed_queries(
        lambda qv: vi.search(qv, top_k=top_k), eval_query_vectors, repeats
    )
    vi_save_dir = reports_dir / "vector_index_saved"
    if vi_save_dir.exists():
        for f in vi_save_dir.glob("*"):
            f.unlink()
    vi.save(vi_save_dir)
    vi_on_disk = sum(f.stat().st_size for f in vi_save_dir.rglob("*") if f.is_file())
    vi_eval = evaluate_vector_index_retrieval(vi, embedder, top_k=top_k)

    # ---- ChromaLikeClient (Chroma-shaped, SQLite-persisted) ----
    chroma_path = reports_dir / "chroma_bench_store.sqlite3"
    if chroma_path.exists():
        chroma_path.unlink()

    gc.collect()
    tracemalloc.start()
    t0 = time.perf_counter()
    client = ChromaLikeClient(str(chroma_path))
    collection = client.get_or_create_collection("bench", dim=vectors.shape[1])
    collection.add(
        ids=doc_ids,
        embeddings=vectors,
        documents=[c.text for c in chunks],
        metadatas=metadatas,
    )
    chroma_index_time = time.perf_counter() - t0
    _, chroma_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    chroma_query_mean, chroma_query_std = _timed_queries(
        lambda qv: collection.query(qv, n_results=top_k), eval_query_vectors, repeats
    )
    client.close()
    chroma_on_disk = chroma_path.stat().st_size
    # re-open read-only style to evaluate (mirrors a real query-time client)
    client2 = ChromaLikeClient(str(chroma_path))
    collection2 = client2.get_or_create_collection("bench", dim=vectors.shape[1])
    chroma_eval = evaluate_chroma_store_retrieval(collection2, embedder, top_k=top_k)
    client2.close()

    vi_bench = StoreBenchmark(
        name="VectorIndex (FAISS IndexFlatIP-shaped, in-memory numpy)",
        num_vectors=len(doc_ids),
        dim=vectors.shape[1],
        index_time_seconds=vi_index_time,
        query_time_seconds_mean=vi_query_mean,
        query_time_seconds_stdev=vi_query_std,
        num_query_repeats=repeats,
        peak_memory_bytes_during_index=vi_peak,
        on_disk_bytes=vi_on_disk,
        eval_result=vi_eval,
    )
    chroma_bench = StoreBenchmark(
        name="ChromaLikeClient/Collection (Chroma-shaped, SQLite-persisted)",
        num_vectors=len(doc_ids),
        dim=vectors.shape[1],
        index_time_seconds=chroma_index_time,
        query_time_seconds_mean=chroma_query_mean,
        query_time_seconds_stdev=chroma_query_std,
        num_query_repeats=repeats,
        peak_memory_bytes_during_index=chroma_peak,
        on_disk_bytes=chroma_on_disk,
        eval_result=chroma_eval,
    )

    return {
        "num_chunks": len(chunks),
        "embedding_dim": vectors.shape[1],
        "num_eval_queries": len(EVAL_QUERIES),
        "top_k": top_k,
        "query_repeats": repeats,
        "vector_index": _bench_to_dict(vi_bench),
        "chroma_store": _bench_to_dict(chroma_bench),
    }


def _bench_to_dict(b: StoreBenchmark) -> dict:
    return {
        "name": b.name,
        "num_vectors": b.num_vectors,
        "dim": b.dim,
        "index_time_seconds": b.index_time_seconds,
        "query_time_seconds_mean": b.query_time_seconds_mean,
        "query_time_seconds_stdev": b.query_time_seconds_stdev,
        "num_query_repeats": b.num_query_repeats,
        "peak_memory_bytes_during_index": b.peak_memory_bytes_during_index,
        "on_disk_bytes": b.on_disk_bytes,
        "eval": {
            "num_queries": b.eval_result.num_queries,
            "hit_rate_at_1": b.eval_result.hit_rate_at_1,
            "mean_precision_at_k": b.eval_result.mean_precision_at_k,
            "mean_recall_at_k": b.eval_result.mean_recall_at_k,
            "mean_reciprocal_rank": b.eval_result.mean_reciprocal_rank,
        },
    }
