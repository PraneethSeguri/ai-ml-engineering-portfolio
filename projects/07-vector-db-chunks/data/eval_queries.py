"""A small, real, hand-labeled evaluation set for retrieval relevance —
Milestone 17's "test retrieval relevance on known query/answer pairs"
requirement.

Each entry is a natural-language question a user might actually ask, paired
with the ``doc_id``(s) from Milestone 16's 5-document corpus
(``projects/06-document-ingestion-chunking/data/corpus.py``) that genuinely
contain the answer — written by reading each document and asking "what
question would this document be the right answer to", not reverse-engineered
from what the embedder happens to retrieve (that would make this evaluation
circular and worthless as a check). A couple of queries deliberately use
different wording than the source document (paraphrase, not keyword overlap)
specifically to test whether the embedding captures meaning rather than
exact words; two queries are "cross-cutting" and legitimately relevant to
more than one document (e.g. "chunking" is discussed in both doc-004 (RAG)
and doc-005 (chunking itself)), which is realistic — a real RAG system often
has more than one acceptable supporting chunk — so ``relevant_doc_ids`` is a
set, not a single id.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EvalQuery:
    query: str
    relevant_doc_ids: frozenset[str]
    note: str = ""


EVAL_QUERIES: list[EvalQuery] = [
    EvalQuery(
        query="What is overfitting in machine learning?",
        relevant_doc_ids=frozenset({"doc-001"}),
        note="direct topic match",
    ),
    EvalQuery(
        query="How can I reduce a model memorizing its training data instead of generalizing?",
        relevant_doc_ids=frozenset({"doc-001"}),
        note="paraphrase of overfitting mitigations, no 'overfitting' keyword used",
    ),
    EvalQuery(
        query="What's the difference between underfitting and overfitting?",
        relevant_doc_ids=frozenset({"doc-001"}),
    ),
    EvalQuery(
        query="Why do we split data into training, validation, and test sets?",
        relevant_doc_ids=frozenset({"doc-002"}),
        note="direct topic match",
    ),
    EvalQuery(
        query="What is data leakage between train and test sets and why is it a problem?",
        relevant_doc_ids=frozenset({"doc-002"}),
    ),
    EvalQuery(
        query="When during model development should the test set actually be used?",
        relevant_doc_ids=frozenset({"doc-002"}),
        note="paraphrase — asks about *when*, not the three-way split by name",
    ),
    EvalQuery(
        query="What is a text embedding and what does it represent?",
        relevant_doc_ids=frozenset({"doc-003"}),
        note="direct topic match",
    ),
    EvalQuery(
        query="How is similarity between two embedding vectors usually measured?",
        relevant_doc_ids=frozenset({"doc-003"}),
    ),
    EvalQuery(
        query="What can be used for sentence embeddings if a real transformer model isn't available?",
        relevant_doc_ids=frozenset({"doc-003"}),
        note="paraphrase referencing this repo's own TF-IDF+SVD fallback",
    ),
    EvalQuery(
        query="What is Retrieval-Augmented Generation and what are its three stages?",
        relevant_doc_ids=frozenset({"doc-004"}),
        note="direct topic match",
    ),
    EvalQuery(
        query="Why would an engineering team use RAG instead of just fine-tuning or retraining a model?",
        relevant_doc_ids=frozenset({"doc-004"}),
    ),
    EvalQuery(
        query="Why do RAG system citations make an answer's source checkable?",
        relevant_doc_ids=frozenset({"doc-004"}),
        note="paraphrase of the 'provenance checkable' sentence in doc-004",
    ),
    EvalQuery(
        query="Why can't a very long document just be embedded all at once?",
        relevant_doc_ids=frozenset({"doc-005"}),
        note="direct topic match",
    ),
    EvalQuery(
        query="What's the trade-off between very small and very large chunk sizes?",
        relevant_doc_ids=frozenset({"doc-005"}),
    ),
    EvalQuery(
        query="How does chunking relate to a retrieval system that finds relevant text for a question?",
        relevant_doc_ids=frozenset({"doc-004", "doc-005"}),
        note="cross-cutting: both the RAG doc and the chunking doc discuss this",
    ),
    EvalQuery(
        query="How does overlap between chunks help preserve context?",
        relevant_doc_ids=frozenset({"doc-005"}),
    ),
]


def all_corpus_doc_ids() -> frozenset[str]:
    """Every doc_id referenced anywhere in EVAL_QUERIES, flattened — used by
    the test suite to sanity-check the eval set itself stays in sync with
    the real corpus (e.g. catches a typo'd doc_id immediately instead of it
    silently never matching anything)."""
    ids: set[str] = set()
    for q in EVAL_QUERIES:
        ids |= q.relevant_doc_ids
    return frozenset(ids)
