"""Tests for `CachingRagPipeline`.

Two layers, deliberately: a fast, fully isolated unit-test layer against a
tiny *fake* pipeline (so these tests assert the caching logic itself,
independent of real retrieval/generation correctness, which Milestone 19
already tests), and a smaller integration layer against the real
`RagPipeline.build_default()` (so the wrapper is proven to actually work
against the real thing, not just an idealized fake).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cached_pipeline import CachingRagPipeline, _normalize_question  # noqa: E402
from pipeline_access import EVAL_QUERIES, RagAnswer, RagPipeline  # noqa: E402
from sqlite_cache import SqliteCache  # noqa: E402


@dataclass
class _FakeAnswer:
    """Same field shape as `RagAnswer`, used by `_FakePipeline` below so
    `CachingRagPipeline` -- which only depends on that shape, not on
    `RagPipeline` by class identity -- can be unit-tested without building
    a real vector store/generator per test."""

    question: str
    answer: str
    sources: list = field(default_factory=list)
    supporting_sentences: list = field(default_factory=list)
    grounded: bool = True
    backend: str = "fake"
    context_chunks: list = field(default_factory=list)


class _FakePipeline:
    """A minimal stand-in for `RagPipeline` that counts real `.ask()`
    calls and returns a deterministic, cheap answer -- lets the caching
    logic be tested in microseconds, independent of real TF-IDF/SVD work."""

    def __init__(self, n_results: int = 3) -> None:
        self._n_results = n_results
        self.real_calls = 0

    def ask(self, question: str, n_results: int | None = None) -> _FakeAnswer:
        self.real_calls += 1
        k = n_results if n_results is not None else self._n_results
        return _FakeAnswer(
            question=question,
            answer=f"answer #{self.real_calls} for '{question}' (k={k})",
            sources=["doc-fake"],
            supporting_sentences=["a fake supporting sentence"],
            grounded=True,
            backend="fake",
            context_chunks=[{"text": "fake chunk", "doc_id": "doc-fake"}],
        )


def test_normalize_question_collapses_case_and_whitespace():
    assert _normalize_question("  What IS Overfitting?  ") == "what is overfitting?"
    assert _normalize_question("what is overfitting?") == "what is overfitting?"


def test_first_ask_is_a_real_miss():
    fake = _FakePipeline()
    cache = SqliteCache()
    caching = CachingRagPipeline(fake, cache)

    answer = caching.ask("What is overfitting?")

    assert fake.real_calls == 1
    assert caching.real_ask_calls == 1
    assert answer.answer == "answer #1 for 'What is overfitting?' (k=3)"


def test_repeated_identical_ask_is_a_real_hit_and_skips_the_underlying_pipeline():
    fake = _FakePipeline()
    cache = SqliteCache()
    caching = CachingRagPipeline(fake, cache)

    first = caching.ask("What is overfitting?")
    second = caching.ask("What is overfitting?")

    # The real proof this milestone requires: the underlying pipeline --
    # standing in for an expensive LLM call -- was only ever actually
    # invoked once.
    assert fake.real_calls == 1
    assert caching.real_ask_calls == 1
    assert first.answer == second.answer
    assert second.answer == "answer #1 for 'What is overfitting?' (k=3)"


def test_cache_hit_is_case_and_whitespace_insensitive():
    fake = _FakePipeline()
    cache = SqliteCache()
    caching = CachingRagPipeline(fake, cache)

    caching.ask("What is overfitting?")
    second = caching.ask("  WHAT is OVERFITTING?  ")

    assert fake.real_calls == 1  # second call was a hit, not a real ask
    assert second.answer == "answer #1 for 'What is overfitting?' (k=3)"


def test_different_questions_are_independent_real_calls():
    fake = _FakePipeline()
    cache = SqliteCache()
    caching = CachingRagPipeline(fake, cache)

    caching.ask("What is overfitting?")
    caching.ask("What is a validation set?")

    assert fake.real_calls == 2
    assert caching.real_ask_calls == 2


def test_same_question_different_n_results_is_a_real_miss_each_time():
    # A correctness requirement, not just a convenience: n_results changes
    # how much context the generator sees, so it can change the real
    # answer. Caching across different n_results values as if they were
    # the same question would be a real bug, caught here.
    fake = _FakePipeline()
    cache = SqliteCache()
    caching = CachingRagPipeline(fake, cache)

    caching.ask("What is overfitting?", n_results=3)
    caching.ask("What is overfitting?", n_results=5)

    assert fake.real_calls == 2


def test_cache_stats_reflects_real_hits_and_misses():
    fake = _FakePipeline()
    cache = SqliteCache()
    caching = CachingRagPipeline(fake, cache)

    caching.ask("q1")  # miss
    caching.ask("q1")  # hit
    caching.ask("q2")  # miss

    stats = caching.cache_stats()
    assert stats["misses"] == 2
    assert stats["hits"] == 1


def test_cache_persists_across_a_fresh_caching_pipeline_instance(tmp_path):
    db_path = str(tmp_path / "ask_cache.sqlite3")
    fake1 = _FakePipeline()

    cache1 = SqliteCache(db_path)
    caching1 = CachingRagPipeline(fake1, cache1)
    first = caching1.ask("What is overfitting?")
    cache1.close()

    fake2 = _FakePipeline()  # a brand-new "process" with its own fake pipeline
    cache2 = SqliteCache(db_path)
    caching2 = CachingRagPipeline(fake2, cache2)
    second = caching2.ask("What is overfitting?")
    cache2.close()

    assert first.answer == second.answer
    # fake2.real_calls == 0 proves the *second process* never had to call
    # its own underlying pipeline at all -- the cached answer came
    # entirely from disk.
    assert fake2.real_calls == 0
    assert caching2.real_ask_calls == 0


# --- Integration tests against the real Milestone 19 RagPipeline --------


def test_real_pipeline_integration_repeated_question_is_a_real_hit():
    with RagPipeline.build_default() as real_pipeline:
        cache = SqliteCache()
        caching = CachingRagPipeline(real_pipeline, cache)

        question = EVAL_QUERIES[0].query
        first = caching.ask(question)
        second = caching.ask(question)

        assert isinstance(first, RagAnswer)
        assert first.answer == second.answer
        assert first.sources == second.sources
        assert caching.real_ask_calls == 1


def test_real_pipeline_integration_two_different_questions_both_real():
    with RagPipeline.build_default() as real_pipeline:
        cache = SqliteCache()
        caching = CachingRagPipeline(real_pipeline, cache)

        q1, q2 = EVAL_QUERIES[0].query, EVAL_QUERIES[1].query
        caching.ask(q1)
        caching.ask(q2)

        assert caching.real_ask_calls == 2
        assert cache.count() == 2
