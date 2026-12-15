"""A small, real, hand-labeled evaluation set of genuinely cross-document
questions for Milestone 23 -- written the same honest way Milestone 17's
`EVAL_QUERIES` were (reading Milestone 16's 5-document corpus, found at
`projects/06-document-ingestion-chunking/data/corpus.py`, and asking "what
two-or-more-document question would these documents together be the right
answer to," not reverse-engineered from whatever the embedder happens to
retrieve).

Milestone 17's own 16-query eval set already has exactly one such
cross-cutting query on record (`relevant_doc_ids={"doc-004", "doc-005"}`,
about chunking and retrieval). This file adds 4 more, each deliberately
spanning a *different* pair of documents than that one and than each other,
so this milestone's multi-document behavior is checked against more than a
single lucky case.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MultiDocEvalQuery:
    query: str
    relevant_doc_ids: frozenset[str]
    note: str = ""


MULTI_DOC_EVAL_QUERIES: list[MultiDocEvalQuery] = [
    MultiDocEvalQuery(
        query=(
            "How does using cross-validation to choose hyperparameters relate "
            "to both avoiding overfitting and still saving the test set for an "
            "honest final check?"
        ),
        relevant_doc_ids=frozenset({"doc-001", "doc-002"}),
        note=(
            "doc-001 (overfitting, cross-validation for hyperparameter choice) "
            "+ doc-002 (why the test set is touched exactly once)"
        ),
    ),
    MultiDocEvalQuery(
        query=(
            "What is an embedding, and why does a retrieval-augmented generation "
            "pipeline need to embed both the documents and the user's question "
            "with the same model?"
        ),
        relevant_doc_ids=frozenset({"doc-003", "doc-004"}),
        note=(
            "doc-003 (what an embedding is) + doc-004 (RAG embeds the question "
            "with the same embedding model used to index the documents)"
        ),
    ),
    MultiDocEvalQuery(
        query=(
            "If a classical TF-IDF fallback is used instead of a real transformer "
            "embedding model, why does that make a RAG evaluation harness that "
            "measures real retrieval accuracy more important, not less?"
        ),
        relevant_doc_ids=frozenset({"doc-003", "doc-004"}),
        note=(
            "doc-003 (TF-IDF fallback, retrieval accuracy measured against a "
            "labeled eval set) + doc-004 (RAG evaluation harness measuring "
            "retrieval precision/recall)"
        ),
    ),
    MultiDocEvalQuery(
        query=(
            "Why would chunking a long document before indexing it change what a "
            "retrieval step can find, and how is that different from simplifying "
            "a model to avoid overfitting its training data?"
        ),
        relevant_doc_ids=frozenset({"doc-001", "doc-005"}),
        note=(
            "doc-005 (why chunking happens, chunk-size trade-offs) + doc-001 "
            "(simplifying a model to reduce overfitting) -- a deliberate "
            "compare/contrast across two unrelated pipeline stages, not a "
            "topic overlap"
        ),
    ),
]


__all__ = ["MultiDocEvalQuery", "MULTI_DOC_EVAL_QUERIES"]
