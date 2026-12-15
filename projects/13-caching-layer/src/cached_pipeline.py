"""Milestone 24: caching layer for repeated *queries* -- the "avoid
redundant LLM calls" half of this milestone's requirement.

Wraps Milestone 19's `RagPipeline` (imported unchanged) with a query-level
cache: the same question (and the same `n_results`) asked twice returns
the cached `RagAnswer` the second time without calling retrieval or
generation again at all. In this repo's documented toolchain substitution
(no network access to a real hosted LLM API -- see Milestone 18's README),
`ExtractiveAnswerGenerator.generate()` *is* the "LLM call" this milestone
means to avoid repeating; `CachingRagPipeline` counts real calls into
`RagPipeline.ask()` (`real_ask_calls`) so the tests can assert that
number directly rather than inferring it from timing alone.

**Why the whole `RagAnswer`, not just retrieval:** caching retrieval alone
(the vector-store query) would still re-run the generator's sentence
scoring on every repeated call -- the more expensive of the two steps for
anything that stands in for a real LLM. Caching the final `RagAnswer`
means a true repeat of the same question is genuinely free the second
time: zero vector-store queries, zero generator calls, a single SQLite
row read.

**Normalization, stated plainly:** the cache key strips surrounding
whitespace and lowercases the question before hashing. "What is
overfitting?" and "what is overfitting?" are the same question to a real
user and should be the same cache entry; this is a deliberate, documented
choice, not an oversight, and is exercised directly in
`tests/test_cached_pipeline.py::test_cache_hit_is_case_and_whitespace_insensitive`.
A case where this *would* be wrong -- a corpus where case carries real
meaning (e.g. code identifiers) -- is noted in the project README as a
known limitation of this specific normalization choice.
"""
from __future__ import annotations

import hashlib

from pipeline_access import RagAnswer, RagPipeline
from sqlite_cache import SqliteCache


def _normalize_question(question: str) -> str:
    return " ".join(question.strip().lower().split())


def _query_key(question: str, n_results: int) -> str:
    normalized = _normalize_question(question)
    digest = hashlib.sha256(f"{normalized}|{n_results}".encode()).hexdigest()[:24]
    return f"ask:{digest}"


def _answer_to_dict(answer: RagAnswer) -> dict:
    return {
        "question": answer.question,
        "answer": answer.answer,
        "sources": list(answer.sources),
        "supporting_sentences": list(answer.supporting_sentences),
        "grounded": answer.grounded,
        "backend": answer.backend,
        "context_chunks": list(answer.context_chunks),
    }


def _dict_to_answer(data: dict) -> RagAnswer:
    return RagAnswer(
        question=data["question"],
        answer=data["answer"],
        sources=list(data["sources"]),
        supporting_sentences=list(data["supporting_sentences"]),
        grounded=data["grounded"],
        backend=data["backend"],
        context_chunks=list(data["context_chunks"]),
    )


class CachingRagPipeline:
    """Drop-in cache wrapper around `RagPipeline`: same `.ask(question)`
    call shape, same `RagAnswer` return type, but a repeated question never
    reaches retrieval or generation again.

    Deliberately does **not** subclass `RagPipeline` -- it wraps one
    instance via composition, so the real pipeline's own tests
    (Milestone 19's) stay untouched and this wrapper can be unit-tested
    entirely against a fake/minimal stand-in pipeline object too
    (`tests/test_cached_pipeline.py` does both: the real
    `RagPipeline.build_default()` for integration coverage, and a tiny
    call-counting fake for fast, isolated unit tests).
    """

    def __init__(self, pipeline: RagPipeline, cache: SqliteCache) -> None:
        self._pipeline = pipeline
        self._cache = cache
        self.real_ask_calls = 0

    def ask(self, question: str, n_results: int | None = None) -> RagAnswer:
        k = n_results if n_results is not None else self._pipeline._n_results  # noqa: SLF001
        key = _query_key(question, k)
        found, cached_value = self._cache.get(key)
        if found:
            return _dict_to_answer(cached_value)

        self.real_ask_calls += 1
        answer = self._pipeline.ask(question, n_results=n_results)
        self._cache.set(key, _answer_to_dict(answer))
        return answer

    @property
    def is_ready(self) -> bool:
        return self._pipeline.is_ready

    def cache_stats(self) -> dict:
        return self._cache.stats().to_dict()

    def close(self) -> None:
        self._pipeline.close()


__all__ = ["CachingRagPipeline"]
