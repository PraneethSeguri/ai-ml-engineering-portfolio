"""Real end-to-end retrieval-relevance tests -- Milestone 17's actual
requirement ("test retrieval relevance on known query/answer pairs"). These
exercise the full real stack with nothing mocked: Milestone 16's real
chunker over its real 5-document corpus, Milestone 8's real embedder fit on
the real chunk text, this project's real SQLite-backed vector store, and the
real hand-labeled query set.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "data"))

from chroma_store import ChromaLikeClient  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from evaluation import aggregate, evaluate_query  # noqa: E402
from index_pipeline import build_chunks, fit_embedder, populate_collection  # noqa: E402

N_RESULTS = 3
N_COMPONENTS = 16  # empirically tuned -- see PROGRESS.md / README for the real sweep


def _build_real_index(db_path):
    chunks = build_chunks()
    embedder = fit_embedder(chunks, n_components=N_COMPONENTS)
    client = ChromaLikeClient(db_path)
    collection = populate_collection(client, chunks, embedder)
    return client, collection, embedder, chunks


def test_chunk_build_reuses_milestone_16_corpus_unchanged(tmp_path):
    chunks = build_chunks()
    doc_ids = {c.doc_id for c in chunks}
    assert doc_ids == {"doc-001", "doc-002", "doc-003", "doc-004", "doc-005"}
    assert all(c.strategy == "sentence_aware" for c in chunks)


def test_every_chunk_gets_indexed(tmp_path):
    client, collection, _, chunks = _build_real_index(tmp_path / "store.sqlite3")
    assert collection.count() == len(chunks)
    client.close()


def test_real_retrieval_hit_rate_at_1_meets_quality_bar(tmp_path):
    """The real pass/fail bar for this milestone: real embeddings, real
    chunks, real queries, real cosine search -- hit_rate@1 must clear a
    meaningful threshold, not just "better than nothing". 0.8 was chosen
    after the real empirical n_components sweep documented in the README
    (0.9375 achieved at n_components=16); 0.8 leaves real margin so this
    test isn't flaky on an unrelated, harmless future corpus tweak while
    still failing loudly if retrieval quality genuinely regresses."""
    client, collection, embedder, _ = _build_real_index(tmp_path / "store.sqlite3")
    results = []
    for eq in EVAL_QUERIES:
        query_vector = embedder.encode([eq.query])[0]
        hits = collection.query(query_vector, n_results=N_RESULTS)[0]
        retrieved_doc_ids = [h.metadata["doc_id"] for h in hits]
        retrieved_chunk_ids = [h.id for h in hits]
        results.append(
            evaluate_query(eq.query, eq.relevant_doc_ids, retrieved_doc_ids, retrieved_chunk_ids)
        )
    agg = aggregate(results)
    client.close()

    assert agg.hit_rate_at_1 >= 0.8, (
        f"hit_rate@1={agg.hit_rate_at_1} is below the 0.8 quality bar -- "
        f"per-query results: {[(r.query, r.hit_at_1) for r in results]}"
    )
    assert agg.mean_recall_at_k >= 0.8


def test_retrieved_chunk_text_is_traceable_back_to_the_real_source_document(tmp_path):
    """Metadata/provenance check specific to a vector DB built on top of
    Milestone 16's chunks: every retrieved chunk's stored `document` text
    must be an exact substring of its source document's real text at the
    recorded `start_char:end_char` offsets -- the same "citation can be
    checked against the source" property RAG actually depends on."""
    client, collection, embedder, chunks = _build_real_index(tmp_path / "store.sqlite3")
    chunks_by_id = {c.chunk_id: c for c in chunks}

    query_vector = embedder.encode(["What is overfitting?"])[0]
    [hits] = collection.query(query_vector, n_results=3)
    assert len(hits) > 0
    for hit in hits:
        source_chunk = chunks_by_id[hit.id]
        assert hit.document == source_chunk.text
        assert hit.metadata["start_char"] == source_chunk.start_char
        assert hit.metadata["end_char"] == source_chunk.end_char
    client.close()


def test_where_filter_restricts_retrieval_to_one_source_document(tmp_path):
    client, collection, embedder, _ = _build_real_index(tmp_path / "store.sqlite3")
    query_vector = embedder.encode(["embeddings and similarity"])[0]
    [hits] = collection.query(query_vector, n_results=10, where={"doc_id": "doc-003"})
    assert len(hits) > 0
    assert all(h.metadata["doc_id"] == "doc-003" for h in hits)
    client.close()


def test_index_is_rebuildable_deterministically(tmp_path):
    """Rebuilding the index twice from the same real corpus and same
    n_components should retrieve identical results for the same query --
    no hidden randomness (e.g. an unseeded SVD) silently making results
    non-reproducible between runs."""
    client1, collection1, embedder1, _ = _build_real_index(tmp_path / "store1.sqlite3")
    client2, collection2, embedder2, _ = _build_real_index(tmp_path / "store2.sqlite3")

    q = "What is Retrieval-Augmented Generation?"
    v1 = embedder1.encode([q])[0]
    v2 = embedder2.encode([q])[0]
    [hits1] = collection1.query(v1, n_results=3)
    [hits2] = collection2.query(v2, n_results=3)

    assert [h.id for h in hits1] == [h.id for h in hits2]
    client1.close()
    client2.close()
