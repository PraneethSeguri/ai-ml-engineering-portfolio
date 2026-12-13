"""Milestone 20: RAG evaluation harness.

Formalizes two separate families of "is this RAG system actually any good"
checks into one small, reusable module -- reusable by this project and, per
the roadmap's own note, by future RAG-related projects (Milestone 21's
LangChain rebuild, Milestone 23's multi-document RAG, etc.) without each one
reinventing retrieval-metric arithmetic or citation-checking logic:

1. **Retrieval quality** -- hit_rate@1, precision@k, recall@k, mean
   reciprocal rank. This is exactly Milestone 17's own
   `projects/07-vector-db-chunks/src/evaluation.py`, imported and reused
   **unchanged**, not reimplemented a second time under a new name. That
   module already does this correctly and has its own passing test suite;
   duplicating it here would just create a second place for the arithmetic
   to silently drift out of sync.
2. **Answer-grounding / citation quality** -- new in this milestone, and the
   actual reason a *RAG* evaluation harness needs more than retrieval
   metrics alone: given a hand-labeled query's `relevant_doc_ids` and the
   real `RagAnswer` Milestone 19's pipeline produced for it, how much of
   what the answer actually *cited* traces back to a document that's
   genuinely relevant, and is every sentence in the answer actually,
   verbatim, present in the retrieved context (the no-hallucination
   guarantee an extractive generator is supposed to provide, re-checked
   here at the evaluation-harness level rather than assumed)?

**Why these stay two separate metric families instead of one blended
score:** a RAG system can retrieve well but still generate a badly-cited
answer (e.g. citing only one of several relevant documents it actually
retrieved), or -- more dangerously -- retrieve poorly yet still produce an
answer that looks confident and "grounded" in whatever irrelevant chunk it
got. Reporting retrieval and generation quality separately is precisely the
practical RAG-engineering lesson documented in Milestone 18's own project
README and restated in this repository's corpus (`doc-004`,
"Retrieval-Augmented Generation (RAG)"): "a RAG evaluation harness that
measures retrieval precision and recall separately from generation quality
... matters so much in practice." Collapsing them into one number would
undo exactly the diagnostic value a real evaluation harness is supposed to
provide -- if a score drops, you want to know *which half* broke.

Cross-project import note: follows the same flat-module-name
``sys.path``-insert convention `pipeline.py` (this project) and
`projects/07-vector-db-chunks/src/index_pipeline.py` already document in
detail.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M06_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"

for _p in (
    _THIS_PROJECT_ROOT / "src",
    _M06_ROOT / "data",
    _M07_ROOT / "src",
    _M07_ROOT / "data",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from corpus import CORPUS  # noqa: E402
from eval_queries import EVAL_QUERIES, EvalQuery  # noqa: E402
from evaluation import (  # noqa: E402
    AggregateEvalResult,
    QueryEvalResult,
)
from evaluation import aggregate as aggregate_retrieval  # noqa: E402
from evaluation import evaluate_query as evaluate_retrieval  # noqa: E402
from pipeline import RagAnswer, RagPipeline  # noqa: E402

# Milestone 16's corpus is the single source of truth for which title
# belongs to which doc_id. `RagAnswer.sources` (built by Milestone 18's
# `ExtractiveAnswerGenerator`) cites documents by *title*, while Milestone
# 17's hand-labeled `EVAL_QUERIES` record relevance by *doc_id* -- this map
# is what lets citation quality be scored apples-to-apples against that
# existing eval set instead of building a third, parallel one.
TITLE_TO_DOC_ID: dict[str, str] = {doc["title"]: doc["doc_id"] for doc in CORPUS}


def _resolve_cited_doc_ids(sources: list[str]) -> frozenset[str]:
    """Map a `RagAnswer`'s cited source titles back to Milestone 16
    doc_ids. Deliberately **not** `.get(title, title)`-defensive: every
    title a real pipeline built on the real built-in corpus can ever cite
    is a key in `TITLE_TO_DOC_ID` by construction, so an unresolved title
    means something upstream (the corpus, the generator, or this map) has
    silently drifted out of sync, and a loud `KeyError` during development
    or CI is a far better outcome than a quietly wrong, under-counted
    citation score. `tests/test_rag_eval_harness.py` proves every real
    built-in document title resolves."""
    return frozenset(TITLE_TO_DOC_ID[title] for title in sources)


@dataclass(frozen=True)
class AnswerEvalResult:
    """Answer-grounding/citation score for one query's real `RagAnswer`."""

    query: str
    relevant_doc_ids: frozenset[str]
    cited_doc_ids: frozenset[str]
    citation_precision: float
    citation_recall: float
    fully_grounded: bool
    non_empty_answer: bool


def evaluate_answer(eq: EvalQuery, answer: RagAnswer) -> AnswerEvalResult:
    """Score one real `RagAnswer` against its hand-labeled `EvalQuery`.

    - ``citation_precision``: of the documents the answer actually cited,
      what fraction are genuinely relevant to the question? (0.0 if nothing
      was cited at all -- an uncited, unsupported answer is not "vacuously
      precise".)
    - ``citation_recall``: of the documents hand-labeled relevant to the
      question, what fraction did the answer's citations actually cover?
    - ``fully_grounded``: is every one of the answer's supporting sentences
      an exact, verbatim substring of the real retrieved context the
      pipeline actually used for this call? This is the no-hallucination
      guarantee extractive generation is supposed to provide, re-verified
      here rather than assumed.
    - ``non_empty_answer``: did the pipeline produce any answer text at all
      (as opposed to failing silently with an empty string)?
    """
    cited_doc_ids = _resolve_cited_doc_ids(answer.sources)
    non_empty_answer = bool(answer.answer and answer.answer.strip())

    citation_precision = (
        len(cited_doc_ids & eq.relevant_doc_ids) / len(cited_doc_ids)
        if cited_doc_ids
        else 0.0
    )
    citation_recall = (
        len(cited_doc_ids & eq.relevant_doc_ids) / len(eq.relevant_doc_ids)
        if eq.relevant_doc_ids
        else 0.0
    )

    all_context_text = " ".join(c["text"] for c in answer.context_chunks)
    fully_grounded = answer.grounded and all(
        sentence in all_context_text for sentence in answer.supporting_sentences
    )

    return AnswerEvalResult(
        query=eq.query,
        relevant_doc_ids=eq.relevant_doc_ids,
        cited_doc_ids=cited_doc_ids,
        citation_precision=citation_precision,
        citation_recall=citation_recall,
        fully_grounded=fully_grounded,
        non_empty_answer=non_empty_answer,
    )


@dataclass(frozen=True)
class AnswerAggregateResult:
    num_queries: int
    mean_citation_precision: float
    mean_citation_recall: float
    citation_hit_rate: float  # fraction of queries citing >=1 relevant doc
    grounded_rate: float
    non_empty_answer_rate: float
    per_query: list[AnswerEvalResult]


def aggregate_answers(results: list[AnswerEvalResult]) -> AnswerAggregateResult:
    """Average the per-query answer-grounding scores into corpus-level
    figures, computed with real arithmetic over the real per-query results
    (same discipline as Milestone 17's own `aggregate()`)."""
    if not results:
        raise ValueError("cannot aggregate an empty list of results")
    n = len(results)
    return AnswerAggregateResult(
        num_queries=n,
        mean_citation_precision=sum(r.citation_precision for r in results) / n,
        mean_citation_recall=sum(r.citation_recall for r in results) / n,
        citation_hit_rate=sum(
            bool(r.cited_doc_ids & r.relevant_doc_ids) for r in results
        )
        / n,
        grounded_rate=sum(r.fully_grounded for r in results) / n,
        non_empty_answer_rate=sum(r.non_empty_answer for r in results) / n,
        per_query=results,
    )


@dataclass(frozen=True)
class RagHarnessReport:
    """The full Milestone 20 harness output: retrieval quality and
    answer-grounding/citation quality, reported side by side rather than
    blended into one score (see module docstring for why)."""

    retrieval: AggregateEvalResult
    answers: AnswerAggregateResult


def run_harness(
    pipeline: RagPipeline,
    eval_queries: list[EvalQuery] | None = None,
    n_results: int = 3,
) -> RagHarnessReport:
    """Run the full, reusable RAG evaluation harness against a live
    `RagPipeline`.

    For every hand-labeled query, calls the pipeline's real `ask()` exactly
    **once** -- not a separate retrieve-only call plus a separate
    generate-only call -- so both metric families score the exact same real
    retrieval the real answer was actually generated from, rather than a
    second, potentially different query result.
    """
    queries = eval_queries if eval_queries is not None else EVAL_QUERIES
    retrieval_results: list[QueryEvalResult] = []
    answer_results: list[AnswerEvalResult] = []
    for eq in queries:
        answer = pipeline.ask(eq.query, n_results=n_results)
        retrieved_doc_ids = [c["doc_id"] for c in answer.context_chunks]
        retrieval_results.append(
            evaluate_retrieval(
                query=eq.query,
                relevant_doc_ids=eq.relevant_doc_ids,
                retrieved_doc_ids=retrieved_doc_ids,
                retrieved_chunk_ids=retrieved_doc_ids,
            )
        )
        answer_results.append(evaluate_answer(eq, answer))
    return RagHarnessReport(
        retrieval=aggregate_retrieval(retrieval_results),
        answers=aggregate_answers(answer_results),
    )


def _query_eval_to_dict(r: QueryEvalResult) -> dict[str, Any]:
    return {
        "query": r.query,
        "relevant_doc_ids": sorted(r.relevant_doc_ids),
        "retrieved_doc_ids": r.retrieved_doc_ids,
        "hit_at_1": r.hit_at_1,
        "precision_at_k": r.precision_at_k,
        "recall_at_k": r.recall_at_k,
        "reciprocal_rank": r.reciprocal_rank,
    }


def _answer_eval_to_dict(r: AnswerEvalResult) -> dict[str, Any]:
    return {
        "query": r.query,
        "relevant_doc_ids": sorted(r.relevant_doc_ids),
        "cited_doc_ids": sorted(r.cited_doc_ids),
        "citation_precision": r.citation_precision,
        "citation_recall": r.citation_recall,
        "fully_grounded": r.fully_grounded,
        "non_empty_answer": r.non_empty_answer,
    }


def report_to_dict(report: RagHarnessReport) -> dict[str, Any]:
    """A plain-dict, JSON-serializable view of a `RagHarnessReport`, used by
    `scripts/run_rag_evaluation.py` to write `reports/rag_evaluation_report.json`."""
    retrieval = report.retrieval
    answers = report.answers
    return {
        "retrieval": {
            "num_queries": retrieval.num_queries,
            "hit_rate_at_1": retrieval.hit_rate_at_1,
            "mean_precision_at_k": retrieval.mean_precision_at_k,
            "mean_recall_at_k": retrieval.mean_recall_at_k,
            "mean_reciprocal_rank": retrieval.mean_reciprocal_rank,
            "per_query": [_query_eval_to_dict(r) for r in retrieval.per_query],
        },
        "answers": {
            "num_queries": answers.num_queries,
            "mean_citation_precision": answers.mean_citation_precision,
            "mean_citation_recall": answers.mean_citation_recall,
            "citation_hit_rate": answers.citation_hit_rate,
            "grounded_rate": answers.grounded_rate,
            "non_empty_answer_rate": answers.non_empty_answer_rate,
            "per_query": [_answer_eval_to_dict(r) for r in answers.per_query],
        },
    }


__all__ = [
    "EVAL_QUERIES",
    "TITLE_TO_DOC_ID",
    "AnswerAggregateResult",
    "AnswerEvalResult",
    "RagHarnessReport",
    "aggregate_answers",
    "evaluate_answer",
    "report_to_dict",
    "run_harness",
]
