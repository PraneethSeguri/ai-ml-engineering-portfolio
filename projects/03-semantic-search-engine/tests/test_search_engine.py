import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data"))

from documents import DOCUMENTS, evaluation_pairs  # noqa: E402
from search_engine import SemanticSearchEngine  # noqa: E402


@pytest.fixture(scope="module")
def engine() -> SemanticSearchEngine:
    eng = SemanticSearchEngine(n_components=16, random_state=42)
    eng.index_documents(
        doc_ids=[d.doc_id for d in DOCUMENTS],
        texts=[d.text for d in DOCUMENTS],
        metadata=[{"category": d.category} for d in DOCUMENTS],
    )
    return eng


def test_index_documents_builds_an_index_with_all_docs(engine: SemanticSearchEngine):
    assert engine.is_indexed
    assert len(engine._index) == len(DOCUMENTS)  # noqa: SLF001 (white-box check)


def test_search_before_indexing_raises():
    fresh = SemanticSearchEngine()
    with pytest.raises(RuntimeError, match="index_documents"):
        fresh.search("anything")


def test_search_returns_requested_number_of_results(engine: SemanticSearchEngine):
    results = engine.search("How do dogs behave?", top_k=5)
    assert len(results) == 5


def test_search_scores_are_sorted_descending(engine: SemanticSearchEngine):
    results = engine.search("How do vector databases work?", top_k=10)
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)


def test_text_for_returns_original_document_text(engine: SemanticSearchEngine):
    text = engine.text_for("an01")
    assert "retriever" in text.lower()


def test_index_documents_rejects_duplicate_doc_ids():
    eng = SemanticSearchEngine()
    with pytest.raises(ValueError, match="unique"):
        eng.index_documents(["a", "a"], ["one", "two"])


def test_index_documents_rejects_mismatched_lengths():
    eng = SemanticSearchEngine()
    with pytest.raises(ValueError, match="same length"):
        eng.index_documents(["a", "b"], ["only one text"])


@pytest.mark.parametrize("top_k", [1, 3, 5])
def test_retrieval_precision_at_k_beats_random_baseline(engine: SemanticSearchEngine, top_k: int):
    """
    Real precision@k evaluation against the 60 ground-truth (query, expected_doc_id)
    pairs in data/documents.py: for each held-out query, does the expected
    document appear anywhere in the top_k search results?

    This is the project's core correctness check, the same role Milestone 8's
    nearest-neighbor accuracy sweep played for the embedder alone: semantic
    search must do meaningfully better than chance, where chance for a
    60-document corpus and top_k results is top_k / 60.
    """
    pairs = evaluation_pairs()
    hits = 0
    for query, expected_doc_id in pairs:
        results = engine.search(query, top_k=top_k)
        if expected_doc_id in {r.doc_id for r in results}:
            hits += 1
    precision = hits / len(pairs)
    random_baseline = top_k / len(DOCUMENTS)

    assert precision > random_baseline * 3, (
        f"precision@{top_k}={precision:.3f} should clearly beat "
        f"random_baseline={random_baseline:.3f} by a wide margin"
    )


def test_same_category_queries_tend_to_retrieve_same_category_docs(engine: SemanticSearchEngine):
    """
    A weaker, more intuitive sanity check: a query clearly about one topic
    (space) should surface mostly same-category documents in its top results,
    not documents from an unrelated category (cooking).
    """
    results = engine.search("Tell me about planets, stars, and galaxies in outer space.", top_k=5)
    categories = [r.metadata.get("category") for r in results]
    assert categories.count("space") >= 3
