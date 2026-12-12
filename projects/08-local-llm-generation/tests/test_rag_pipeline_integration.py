"""Real end-to-end tests: Milestone 16's real chunker/corpus, Milestone 8's
real embedder, Milestone 17's real SQLite vector store, and this
milestone's real extractive answer generator -- nothing mocked, the same
discipline Milestone 17's own `test_integration.py` established.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PORTFOLIO_ROOT = PROJECT_ROOT.parent
M07_ROOT = PORTFOLIO_ROOT / "07-vector-db-chunks"

for p in (PROJECT_ROOT / "src", M07_ROOT / "src", M07_ROOT / "data"):
    sys.path.insert(0, str(p))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from chroma_store import ChromaLikeClient  # noqa: E402
from eval_queries import EVAL_QUERIES  # noqa: E402
from index_pipeline import build_chunks, fit_embedder, populate_collection  # noqa: E402
from rag_pipeline import answer_question, retrieve  # noqa: E402

N_COMPONENTS = 16


def _build_real_index(db_path):
    chunks = build_chunks()
    embedder = fit_embedder(chunks, n_components=N_COMPONENTS)
    client = ChromaLikeClient(db_path)
    collection = populate_collection(client, chunks, embedder)
    return client, collection, embedder


def test_retrieve_returns_plain_dicts_with_expected_keys(tmp_path):
    client, collection, embedder = _build_real_index(tmp_path / "store.sqlite3")
    results = retrieve("What is overfitting?", collection, embedder, n_results=3)
    client.close()
    assert len(results) == 3
    for r in results:
        assert {"text", "source", "doc_id", "distance"} <= r.keys()
        assert isinstance(r["text"], str) and r["text"]


def test_answer_question_full_stack_grounds_answer_in_real_retrieved_text(tmp_path):
    client, collection, embedder = _build_real_index(tmp_path / "store.sqlite3")
    generator = ExtractiveAnswerGenerator()
    answer, context_chunks = answer_question(
        "What is overfitting in machine learning?", collection, embedder, generator
    )
    client.close()

    assert answer.grounded is True
    cited_doc_ids = {c["doc_id"] for c in context_chunks if c["source"] in answer.sources}
    assert "doc-001" in cited_doc_ids
    all_context_text = " ".join(c["text"] for c in context_chunks)
    for sentence in answer.supporting_sentences:
        assert sentence in all_context_text


def test_grounded_and_relevant_rate_meets_quality_bar_over_all_eval_queries(tmp_path):
    """The real pass/fail bar for Milestone 18's generation stage: for every
    one of Milestone 17's 16 hand-labeled eval queries, the generated
    answer's cited source(s) must trace back to at least one hand-labeled
    relevant document. 0.85 leaves real margin below the 1.0 this
    milestone's own demo run achieves (see PROGRESS.md/README), so this
    fails loudly on a genuine regression without being flaky on a harmless
    corpus tweak."""
    client, collection, embedder = _build_real_index(tmp_path / "store.sqlite3")
    generator = ExtractiveAnswerGenerator()

    n_grounded_and_relevant = 0
    failures = []
    for eq in EVAL_QUERIES:
        answer, context_chunks = answer_question(eq.query, collection, embedder, generator)
        cited_doc_ids = {c["doc_id"] for c in context_chunks if c["source"] in answer.sources}
        ok = answer.grounded and bool(cited_doc_ids & eq.relevant_doc_ids)
        if ok:
            n_grounded_and_relevant += 1
        else:
            failures.append(eq.query)
    client.close()

    rate = n_grounded_and_relevant / len(EVAL_QUERIES)
    assert rate >= 0.85, f"grounded_and_relevant_rate={rate}; failing queries: {failures}"


def test_answer_never_includes_sentences_from_unretrieved_documents(tmp_path):
    """Anti-hallucination integration check: restrict retrieval to a single
    unrelated document via a tiny n_results and confirm the generator never
    fabricates content about a document that wasn't retrieved at all."""
    client, collection, embedder = _build_real_index(tmp_path / "store.sqlite3")
    generator = ExtractiveAnswerGenerator()
    answer, context_chunks = answer_question(
        "What is Retrieval-Augmented Generation?",
        collection,
        embedder,
        generator,
        n_results=1,
    )
    client.close()
    retrieved_doc_ids = {c["doc_id"] for c in context_chunks}
    assert len(retrieved_doc_ids) <= 1
    all_context_text = " ".join(c["text"] for c in context_chunks)
    for sentence in answer.supporting_sentences:
        assert sentence in all_context_text
