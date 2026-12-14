"""Real, end-to-end tests for `ChromaLikeRetriever` -- a real Milestone 17
vector store, indexed with a real Milestone 8 embedder, over a small
in-memory corpus built just for these tests (not mocked)."""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
M07_ROOT = PROJECT_ROOT.parent / "07-vector-db-chunks"
M02_ROOT = PROJECT_ROOT.parent / "02-embeddings-semantic-search"

for p in (PROJECT_ROOT / "src", M07_ROOT / "src", M02_ROOT / "src"):
    sys.path.insert(0, str(p))

from chroma_store import ChromaLikeClient  # noqa: E402
from documents import Document  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402
from retrievers import ChromaLikeRetriever, format_docs  # noqa: E402

TEXTS = [
    "Overfitting happens when a model memorizes training data noise.",
    "A train/validation/test split estimates generalization honestly.",
    "Embeddings map text into dense numeric vectors for similarity search.",
]
METADATAS = [
    {"doc_id": "d1", "title": "Overfitting"},
    {"doc_id": "d2", "title": "Data Splits"},
    {"doc_id": "d3", "title": "Embeddings"},
]


@pytest.fixture
def retriever():
    embedder = SentenceEmbedder(n_components=2).fit(TEXTS)
    client = ChromaLikeClient(":memory:")
    vectors = embedder.encode(TEXTS)
    collection = client.get_or_create_collection("test_docs", dim=vectors.shape[1])
    collection.add(
        ids=[m["doc_id"] for m in METADATAS],
        embeddings=vectors,
        documents=TEXTS,
        metadatas=METADATAS,
    )
    r = ChromaLikeRetriever(collection, embedder, k=2)
    yield r
    client.close()


def test_get_relevant_documents_returns_document_objects(retriever):
    docs = retriever.get_relevant_documents("What is overfitting?")
    assert len(docs) == 2
    assert all(isinstance(d, Document) for d in docs)


def test_invoke_matches_get_relevant_documents(retriever):
    assert retriever.invoke("embeddings") == retriever.get_relevant_documents("embeddings")


def test_top_result_is_the_actually_relevant_document(retriever):
    docs = retriever.get_relevant_documents("What causes a model to memorize noise?")
    assert docs[0].metadata["doc_id"] == "d1"


def test_citation_uses_title_not_shared_source_field(retriever):
    docs = retriever.get_relevant_documents("overfitting")
    assert docs[0].metadata["citation"] == "Overfitting"


def test_empty_query_raises_value_error(retriever):
    with pytest.raises(ValueError):
        retriever.get_relevant_documents("")


def test_format_docs_joins_with_citation_prefix(retriever):
    docs = retriever.get_relevant_documents("embeddings")
    formatted = format_docs(docs)
    assert formatted.count("[") == len(docs)
    assert all(d.page_content in formatted for d in docs)


def test_retriever_is_a_runnable_and_composes_with_pipe(retriever):
    from runnables import RunnableLambda

    chain = retriever | RunnableLambda(format_docs)
    result = chain.invoke("overfitting")
    assert isinstance(result, str)
    assert "Overfitting" in result
