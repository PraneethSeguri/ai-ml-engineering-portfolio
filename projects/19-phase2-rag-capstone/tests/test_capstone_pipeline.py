"""Tests for Milestone 30's `CapstoneRagPipeline` -- the real composition
of Milestones 16-29 this capstone exists to prove, not just assert.

A single module-scoped pipeline is built once (it starts a real HTTP
server thread for the Milestone 26 SQS emulator, so building one per test
would be both slow and would leak threads), mirroring the fixture
discipline `projects/14-rag-api-service/tests/test_app.py` already uses
for its own two engines.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from capstone_pipeline import CapstoneRagPipeline  # noqa: E402


@pytest.fixture(scope="module")
def pipeline():
    pipeline = CapstoneRagPipeline.build_default()
    yield pipeline
    pipeline.close()


@pytest.fixture(autouse=True)
def _reset_stats_and_cache(pipeline):
    """Every test gets a clean cache and zeroed stats, so one test's
    cache hit doesn't silently change another test's expected
    `real_ask_calls`/`cache_hits` count -- the vector index itself
    (including anything ingested by earlier tests) is deliberately left
    alone, matching how a real running service's index persists across
    requests."""
    pipeline._cache.clear()  # noqa: SLF001
    pipeline.stats.real_ask_calls = 0
    pipeline.stats.cache_hits = 0
    pipeline.stats.cache_misses = 0
    pipeline.stats.answered = 0
    pipeline.stats.refused = 0
    yield


class TestColdStart:
    def test_pipeline_is_ready_after_build_default(self, pipeline):
        assert pipeline.is_ready is True

    def test_queue_url_points_at_the_ingestion_queue(self, pipeline):
        assert "capstone-ingestion" in pipeline.queue_url


class TestGuardrailedAskThroughCapstone:
    def test_in_domain_question_is_answered_and_grounded(self, pipeline):
        result = pipeline.ask("What is overfitting?")
        assert result["refused"] is False
        assert result["grounded"] is True
        assert result["sources"]
        assert result["report"]["passed"] is True

    def test_out_of_domain_question_is_refused(self, pipeline):
        result = pipeline.ask("What is the weather like in Tokyo today?")
        assert result["refused"] is True
        assert result["sources"] == []
        assert result["report"]["passed"] is False
        failed_names = {c["name"] for c in result["report"]["checks"] if not c["passed"]}
        assert "vocabulary_overlap" in failed_names

    def test_refusal_message_matches_guardrails_constant(self, pipeline):
        from capstone_access import REFUSAL_MESSAGE

        result = pipeline.ask("What is the weather like in Tokyo today?")
        assert result["answer"] == REFUSAL_MESSAGE


class TestQueryCaching:
    def test_repeated_question_is_a_cache_hit_and_skips_real_ask(self, pipeline):
        pipeline.ask("What is a vector database?")
        assert pipeline.stats.real_ask_calls == 1
        assert pipeline.stats.cache_misses == 1

        pipeline.ask("What is a vector database?")
        assert pipeline.stats.real_ask_calls == 1  # unchanged: no second real call
        assert pipeline.stats.cache_hits == 1

    def test_cache_hit_returns_identical_payload_to_the_original_answer(self, pipeline):
        first = pipeline.ask("What is RAG?")
        second = pipeline.ask("What is RAG?")
        assert first == second

    def test_a_refusal_is_also_cached(self, pipeline):
        pipeline.ask("What is the capital of France?")
        assert pipeline.stats.real_ask_calls == 1
        pipeline.ask("What is the capital of France?")
        assert pipeline.stats.real_ask_calls == 1
        assert pipeline.stats.refused == 2  # one miss, one hit, both counted as refused

    def test_different_n_results_is_a_separate_cache_key(self, pipeline):
        pipeline.ask("What is overfitting?", n_results=1)
        pipeline.ask("What is overfitting?", n_results=5)
        assert pipeline.stats.real_ask_calls == 2

    def test_case_and_whitespace_insensitive_cache_key(self, pipeline):
        pipeline.ask("what is overfitting?")
        pipeline.ask("  What Is Overfitting?  ")
        assert pipeline.stats.real_ask_calls == 1


class TestAsyncIngestion:
    def test_ingested_document_is_not_retrievable_until_processed(self, pipeline):
        before = pipeline.ask("What does a pooling layer do to overfitting?")
        # Not yet in the index at all, so "Pooling Layers" cannot be among
        # the cited sources yet (whether or not the guardrails happen to
        # refuse outright depends on embedding-space noise -- Milestone
        # 29's own README documents that a single similarity score alone
        # can occasionally be fooled; the vocabulary-overlap guardrail is
        # the independent signal that matters here, and either way the
        # new document's title cannot legitimately be cited yet).
        assert "Pooling Layers" not in before["sources"]

        pipeline.ingest_document(
            {
                "doc_id": "capstone-test-doc-1",
                "title": "Pooling Layers",
                "source": "test-suite",
                # Reuses real vocabulary already in the cold-start corpus
                # ("model", "overfitting", "training", "data") alongside
                # new terms, so this test exercises the *working* path of
                # async ingestion distinctly from the known-limitation
                # path exercised below.
                "text": (
                    "A pooling layer reduces the spatial size of a model's "
                    "feature maps. Pooling also helps control overfitting "
                    "by reducing the number of parameters the training "
                    "process has to learn from the data."
                ),
            }
        )
        # Still not retrievable: only enqueued, not yet processed.
        mid_flight = pipeline.ask("What does a pooling layer do to overfitting?")
        assert "Pooling Layers" not in mid_flight["sources"]

        result = pipeline.process_ingestion_queue()
        assert result.document_ids_ingested == ["capstone-test-doc-1"]
        assert result.chunks_produced >= 1
        assert pipeline.stats.chunks_added_via_ingestion >= 1

        after = pipeline.ask("What does a pooling layer do to overfitting?")
        assert after["refused"] is False
        assert "Pooling Layers" in after["sources"]

    def test_ingest_then_process_clears_the_query_cache(self, pipeline):
        pipeline.ask("What is overfitting?")
        assert pipeline._cache.count() > 0  # noqa: SLF001

        pipeline.ingest_document(
            {
                "doc_id": "capstone-test-doc-2",
                "title": "Regularization Notes",
                "source": "test-suite",
                "text": (
                    "Regularization adds a penalty term to a model's "
                    "training objective to reduce overfitting on the "
                    "training data."
                ),
            }
        )
        pipeline.process_ingestion_queue()
        assert pipeline._cache.count() == 0  # noqa: SLF001

    def test_documented_known_limitation_novel_vocabulary_still_refused(self, pipeline):
        """A real, honest finding (see this project's README "Known
        limitations"): a document whose question-relevant vocabulary is
        *entirely* novel (never seen by the cold-start-fitted TF-IDF
        vectorizer) is correctly added to the vector index by
        `process_ingestion_queue()`, but a question that leans on that
        same novel vocabulary can still fail the vocabulary-overlap
        guardrail, because `SentenceEmbedder`'s vectorizer is fit once at
        cold start and never re-fit on ingested text. This test exists to
        keep that trade-off honest and visible (fail loudly if a future
        change silently "fixes" it without the README being updated),
        not to assert it as desirable behavior."""
        pipeline.ingest_document(
            {
                "doc_id": "capstone-test-doc-3",
                "title": "Zorblax Protocol",
                "source": "test-suite",
                "text": (
                    "The zorblax protocol synchronizes flibberwidgets "
                    "across a quantig lattice using hextuple frobnication."
                ),
            }
        )
        result = pipeline.process_ingestion_queue()
        assert result.document_ids_ingested == ["capstone-test-doc-3"]

        answer = pipeline.ask("What does the zorblax protocol synchronize?")
        assert answer["refused"] is True
        failed_names = {c["name"] for c in answer["report"]["checks"] if not c["passed"]}
        assert "vocabulary_overlap" in failed_names


class TestPoisonMessageHandling:
    def test_malformed_ingest_record_is_retried_then_dead_lettered(self, pipeline):
        # Bypass the API/schema validation and enqueue a raw, invalid
        # record directly onto the real SQS queue -- the same malformed-
        # message path Milestone 26's own tests exercise, now against a
        # dedicated short-visibility-timeout queue on this capstone's own
        # live emulator server, so the retry/redrive cycle completes
        # within a fast test instead of waiting out the main ingestion
        # queue's real 30s visibility timeout.
        from capstone_access import SqsClient, enqueue_documents, run_consumer_until_drained

        sqs: SqsClient = pipeline._sqs  # noqa: SLF001
        sqs.create_queue(QueueName="poison-test-dlq")
        sqs.create_queue(
            QueueName="poison-test-queue",
            VisibilityTimeout=0.05,
            MaxReceiveCount=2,
            DeadLetterQueueName="poison-test-dlq",
        )
        test_queue_url = f"{sqs.endpoint_url}/queues/poison-test-queue"
        enqueue_documents(
            sqs,
            test_queue_url,
            [{"doc_id": "", "title": "bad", "source": "bad", "text": "bad"}],
        )
        result, _chunks = run_consumer_until_drained(
            sqs, test_queue_url, max_passes=10, sleep_between_passes=0.06
        )
        # Invalid doc_id -> DocumentValidationError inside _parse_and_chunk
        # -> left un-deleted -> redelivered until MaxReceiveCount=2 is
        # exceeded -> moved to the DLQ by the redrive sweep. Nothing was
        # ever silently dropped.
        assert result.document_ids_ingested == []
        assert result.dead_lettered_message_ids
        assert result.poison_message_retries >= 1
