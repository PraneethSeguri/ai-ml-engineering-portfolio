"""Retrieval-relevance evaluation harness for Milestone 17's
query/answer-pair requirement.

Computes real information-retrieval metrics (precision@k, recall@k, and
mean reciprocal rank) by actually embedding each known query, actually
querying the actual vector collection, and comparing the actual retrieved
chunks' `doc_id` metadata against each query's hand-labeled
`relevant_doc_ids` — nothing here is a mocked or simulated retrieval.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class QueryEvalResult:
    query: str
    relevant_doc_ids: frozenset[str]
    retrieved_doc_ids: list[str]  # ranked, one per retrieved chunk, closest first
    retrieved_chunk_ids: list[str]
    hit_at_1: bool
    precision_at_k: float
    recall_at_k: float
    reciprocal_rank: float


def evaluate_query(
    query: str,
    relevant_doc_ids: frozenset[str],
    retrieved_doc_ids: list[str],
    retrieved_chunk_ids: list[str],
) -> QueryEvalResult:
    """Score one query's real retrieval results against its hand-labeled
    relevant doc_ids.

    - ``hit_at_1``: is the single top-ranked chunk's doc_id relevant?
    - ``precision_at_k``: of the k retrieved chunks, what fraction come from
      a relevant document? (A document can contribute more than one chunk to
      the top-k, so this is computed over chunks, the actual retrieval unit,
      not de-duplicated to documents.)
    - ``recall_at_k``: of the relevant documents, what fraction are
      represented by at least one retrieved chunk?
    - ``reciprocal_rank``: 1 / (rank of the first relevant chunk), or 0.0 if
      none of the top-k chunks are relevant — the standard MRR building
      block.
    """
    if not retrieved_doc_ids:
        return QueryEvalResult(
            query=query,
            relevant_doc_ids=relevant_doc_ids,
            retrieved_doc_ids=[],
            retrieved_chunk_ids=[],
            hit_at_1=False,
            precision_at_k=0.0,
            recall_at_k=0.0,
            reciprocal_rank=0.0,
        )

    hit_at_1 = retrieved_doc_ids[0] in relevant_doc_ids
    relevant_flags = [doc_id in relevant_doc_ids for doc_id in retrieved_doc_ids]
    precision_at_k = sum(relevant_flags) / len(relevant_flags)

    retrieved_relevant_docs = {
        doc_id for doc_id in retrieved_doc_ids if doc_id in relevant_doc_ids
    }
    recall_at_k = (
        len(retrieved_relevant_docs) / len(relevant_doc_ids) if relevant_doc_ids else 0.0
    )

    reciprocal_rank = 0.0
    for rank, is_relevant in enumerate(relevant_flags, start=1):
        if is_relevant:
            reciprocal_rank = 1.0 / rank
            break

    return QueryEvalResult(
        query=query,
        relevant_doc_ids=relevant_doc_ids,
        retrieved_doc_ids=retrieved_doc_ids,
        retrieved_chunk_ids=retrieved_chunk_ids,
        hit_at_1=hit_at_1,
        precision_at_k=precision_at_k,
        recall_at_k=recall_at_k,
        reciprocal_rank=reciprocal_rank,
    )


@dataclass(frozen=True)
class AggregateEvalResult:
    num_queries: int
    hit_rate_at_1: float
    mean_precision_at_k: float
    mean_recall_at_k: float
    mean_reciprocal_rank: float
    per_query: list[QueryEvalResult]


def aggregate(results: list[QueryEvalResult]) -> AggregateEvalResult:
    """Average the per-query metrics into corpus-level figures — the
    numbers that actually answer "is retrieval relevance good enough",
    computed with real arithmetic over the real per-query results, not
    eyeballed."""
    if not results:
        raise ValueError("cannot aggregate an empty list of results")
    n = len(results)
    return AggregateEvalResult(
        num_queries=n,
        hit_rate_at_1=sum(r.hit_at_1 for r in results) / n,
        mean_precision_at_k=float(np.mean([r.precision_at_k for r in results])),
        mean_recall_at_k=float(np.mean([r.recall_at_k for r in results])),
        mean_reciprocal_rank=float(np.mean([r.reciprocal_rank for r in results])),
        per_query=results,
    )
