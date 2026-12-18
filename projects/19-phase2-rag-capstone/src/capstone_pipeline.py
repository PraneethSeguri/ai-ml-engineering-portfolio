"""Milestone 30 -- Phase 2 capstone pipeline.

The roadmap's requirement, verbatim: "a polished, documented RAG
application combining Milestones 16-29 into one deployable (locally)
project." This module is the one object that actually does that
combining -- not a re-implementation of any prior milestone, a real
composition of the ones that matter for a running system, each imported
unchanged through `capstone_access`:

    ingest (M16/06) -> chunk (M16/06) -> embed (M18/08, via M17/07's
    index_pipeline) -> vector store (M17/07) -> retrieve + extractive
    generate (M19/09) -> guardrails (M29/18) -> query cache (M24/13)
    -> async re-ingestion queue (M26/15)

Two milestones (M20 eval harness, M21 LCEL rebuild, M22 prompt testing,
M23 multi-doc attribution, M27 GCP deploy emulator, M28 vector-DB deep
dive) are *methodology/comparison* milestones rather than always-on
runtime components of a single deployed pipeline -- M23's multi-document
attribution is already exercised for real here (every `CapstoneAnswer`
carries the real `sources` list `RagPipeline.ask()` produces, spanning
however many of the corpus's documents the top-k retrieval touches), and
M27/M28's emulators and comparisons are referenced in this project's
README as the deployment/retrieval-tuning story behind the choices this
pipeline actually ships with (sentence-aware chunking, the Chroma-like
store), rather than re-run as separate runtime code paths inside the one
capstone app -- re-running a deep-dive *comparison* on every request
would not make the capstone itself better, it would just repeat work M28
already did once and documented.

**New composition, not just forwarding:** `CapstoneRagPipeline.ask()`
caches the *guarded* answer (including refusals), not the un-guarded
`RagAnswer` Milestone 24's own `CachingRagPipeline` caches -- caching a
refusal is deliberate and new: a refused out-of-domain question asked
twice should be answered "no" instantly the second time too, without
re-running retrieval, generation, *and* all three guardrail checks again.
`ingest_document()` / `process_ingestion_queue()` are entirely new:
nothing in Milestones 16-29 wires the SQS-style queue (M26) up to
*actually* extend the live, already-serving vector index -- M26's own
project proves the queue's reliability machinery against Milestone 16's
synchronous chunking function in isolation, but never touches a running
`Collection`. Here, a successfully drained message's chunks are embedded
with the *already-fitted* embedder and appended to the *already-open*
collection, so new documents become retrievable without rebuilding the
whole index or restarting the process -- and the query cache is
invalidated on every successful ingest, since a cached answer computed
before a new document existed could now be stale or newly refusable.
"""
from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field

from capstone_access import (
    ConsumeResult,
    DocumentValidationError,
    GuardedAnswer,
    GuardrailedRagPipeline,
    RagPipeline,
    SqliteCache,
    SqsClient,
    SqsClientError,
    create_sqs_emulator_app,
    enqueue_documents,
    run_consumer_until_drained,
)
from werkzeug.serving import BaseWSGIServer, make_server

INGESTION_QUEUE_NAME = "capstone-ingestion"
INGESTION_DLQ_NAME = "capstone-ingestion-dlq"


class _EmulatorServerThread(threading.Thread):
    """A real HTTP server thread for the Milestone 26 SQS emulator,
    following the exact pattern `projects/15-aws-sqs-ingestion-queue/
    tests/test_sqs_client.py` already uses to test `SqsClient` against a
    real socket. The capstone needs this at *runtime*, not just in tests:
    `SqsClient` is written entirely against boto3's HTTP-call shape (see
    that project's own docstrings), so giving it a real local HTTP server
    to call is what makes `ingest_document()` a genuine queue operation
    (survives a message being received-but-not-deleted, has a real
    dead-letter path) rather than a same-process function call dressed up
    to look like one.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        super().__init__(daemon=True)
        self._app = create_sqs_emulator_app()
        self.server: BaseWSGIServer = make_server(host, port, self._app)
        self.port = self.server.server_port

    def run(self) -> None:  # pragma: no cover - thread body, exercised via effects
        self.server.serve_forever()

    def shutdown(self) -> None:
        self.server.shutdown()


def _normalize_question(question: str) -> str:
    return " ".join(question.strip().lower().split())


def _query_key(question: str, n_results: int) -> str:
    normalized = _normalize_question(question)
    digest = hashlib.sha256(f"{normalized}|{n_results}".encode()).hexdigest()[:24]
    return f"capstone_ask:{digest}"


def _guarded_to_dict(guarded: GuardedAnswer) -> dict:
    return {
        "question": guarded.question,
        "answer": guarded.answer,
        "refused": guarded.refused,
        "sources": list(guarded.sources),
        "report": guarded.report.to_dict(),
        "grounded": guarded.rag_answer.grounded if guarded.rag_answer else None,
    }


@dataclass
class CapstoneStats:
    """Real, inspectable runtime counters -- what `/stats` reports and
    what `scripts/run_capstone_eval.py` asserts against, instead of
    claiming "it works" with nothing to check."""

    real_ask_calls: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    answered: int = 0
    refused: int = 0
    documents_ingested: int = 0
    chunks_added_via_ingestion: int = 0
    poison_messages_retried: int = 0
    dead_lettered_message_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "real_ask_calls": self.real_ask_calls,
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "answered": self.answered,
            "refused": self.refused,
            "documents_ingested": self.documents_ingested,
            "chunks_added_via_ingestion": self.chunks_added_via_ingestion,
            "poison_messages_retried": self.poison_messages_retried,
            "dead_lettered_message_ids": list(self.dead_lettered_message_ids),
        }


class CapstoneRagPipeline:
    """The one object the Phase 2 capstone app serves behind its API.

    Composition, by construction:
        ``self._guarded``  -- Milestone 29's `GuardrailedRagPipeline`,
                               itself wrapping Milestone 19's `RagPipeline`
                               (Milestones 02/07/08/16/17/18/19/29).
        ``self._cache``    -- Milestone 24's `SqliteCache` primitive, used
                               here to cache the *guarded* answer.
        ``self._sqs``      -- Milestone 26's real SQS-emulator client,
                               pointed at a real local HTTP server this
                               object owns, for async document ingestion.
    """

    def __init__(
        self,
        guarded_pipeline: GuardrailedRagPipeline,
        cache: SqliteCache,
        sqs_client: SqsClient,
        queue_url: str,
        dlq_url: str,
        *,
        server_thread: _EmulatorServerThread | None = None,
    ) -> None:
        self._guarded = guarded_pipeline
        self._cache = cache
        self._sqs = sqs_client
        self._queue_url = queue_url
        self._dlq_url = dlq_url
        self._server_thread = server_thread
        self.stats = CapstoneStats()

    @classmethod
    def build_default(
        cls,
        *,
        db_path: str = ":memory:",
        cache_db_path: str = ":memory:",
        n_results: int = 3,
    ) -> CapstoneRagPipeline:
        """The one real, documented cold-start path: build Milestone 19's
        full pipeline (which itself chunks + embeds + indexes Milestone
        16's built-in corpus and wraps Milestone 18's generator), wrap it
        with Milestone 29's guardrails, open a Milestone 24 cache, and
        start a real Milestone 26 SQS emulator server + queue + DLQ for
        async ingestion. Mirrors `RagPipeline.build_default()` /
        `GuardrailedRagPipeline.__init__` exactly -- no second,
        undocumented way to assemble this pipeline exists.
        """
        base_pipeline = RagPipeline.build_default(db_path=db_path, n_results=n_results)
        guarded = GuardrailedRagPipeline(base_pipeline)
        cache = SqliteCache(cache_db_path)

        server_thread = _EmulatorServerThread()
        server_thread.start()
        time.sleep(0.2)  # let the real socket bind before the client calls it
        sqs = SqsClient(endpoint_url=f"http://127.0.0.1:{server_thread.port}")
        # The DLQ must exist before the main queue declares it as a
        # redrive target (see `sqs_storage.SqsBackend.create_queue`'s own
        # validation), so create it first.
        dlq_url = sqs.create_queue(QueueName=INGESTION_DLQ_NAME)["QueueUrl"]
        queue_url = sqs.create_queue(
            QueueName=INGESTION_QUEUE_NAME,
            MaxReceiveCount=3,
            DeadLetterQueueName=INGESTION_DLQ_NAME,
        )["QueueUrl"]

        return cls(
            guarded,
            cache,
            sqs,
            queue_url,
            dlq_url,
            server_thread=server_thread,
        )

    @property
    def is_ready(self) -> bool:
        return self._guarded._pipeline.is_ready  # noqa: SLF001

    @property
    def queue_url(self) -> str:
        return self._queue_url

    def ask(self, question: str, n_results: int | None = None) -> dict:
        """Cached, guardrailed question answering. A repeated question
        (same text, same `n_results`) returns the cached guarded answer
        without touching retrieval, generation, or any guardrail check a
        second time."""
        k = n_results if n_results is not None else 3
        key = _query_key(question, k)
        found, cached_value = self._cache.get(key)
        if found:
            self.stats.cache_hits += 1
            if cached_value["refused"]:
                self.stats.refused += 1
            else:
                self.stats.answered += 1
            return cached_value

        self.stats.cache_misses += 1
        self.stats.real_ask_calls += 1
        guarded = self._guarded.ask(question, n_results=n_results)
        result = _guarded_to_dict(guarded)
        self._cache.set(key, result)
        if guarded.refused:
            self.stats.refused += 1
        else:
            self.stats.answered += 1
        return result

    def ingest_document(self, record: dict) -> str:
        """Enqueue one new raw document record
        (`doc_id`/`title`/`source`/`text`) onto the real Milestone 26
        queue. Returns the SQS message ID. The document is **not** yet
        retrievable at this point -- `process_ingestion_queue()` is the
        consumer step that actually chunks it and extends the live
        index, mirroring the real at-least-once/async-processing
        semantics this milestone's queue exists to provide (a crashed
        consumer must not lose the message)."""
        message_ids = enqueue_documents(self._sqs, self._queue_url, [record])
        return message_ids[0]

    def process_ingestion_queue(self, max_chars: int = 400) -> ConsumeResult:
        """Drain whatever is currently queued, chunking each valid
        message with Milestone 16's sentence-aware chunker (the same
        strategy the cold-start index already uses -- consistency, not
        a second chunking policy), embed the new chunks with the
        *already-fitted* embedder, and append them to the *already-open*
        Milestone 17 collection so they become retrievable immediately,
        without rebuilding the index or restarting the process.

        A known, documented limitation (stated honestly rather than
        hidden): the embedder's TF-IDF vocabulary was fit once at cold
        start on the original corpus. A newly ingested document's own
        novel vocabulary will embed with those words effectively
        ignored (`TfidfVectorizer.transform` silently drops
        out-of-vocabulary terms), so a query that leans heavily on words
        *only* the new document introduces may retrieve it with a
        weaker similarity score than a full re-fit would give, and may
        even fail the vocabulary-overlap guardrail for the same reason
        -- a real trade-off of serving reads during writes instead of a
        full, blocking re-index on every ingested document. See this
        project's README, "Known limitations," for the honest write-up
        and what a production system would do instead (e.g. periodic
        re-fit + hot-swap, or an embedder that doesn't need one, such as
        a true dense sentence-transformer).
        """
        result, new_chunks = run_consumer_until_drained(
            self._sqs, self._queue_url, max_chars=max_chars
        )
        self.stats.poison_messages_retried += result.poison_message_retries
        self.stats.dead_lettered_message_ids.extend(result.dead_lettered_message_ids)
        self.stats.documents_ingested += len(result.document_ids_ingested)

        if new_chunks:
            pipeline = self._guarded._pipeline  # noqa: SLF001
            embedder = pipeline._embedder  # noqa: SLF001
            collection = pipeline._collection  # noqa: SLF001
            vectors = embedder.encode([c.text for c in new_chunks])
            collection.add(
                ids=[c.chunk_id for c in new_chunks],
                embeddings=vectors,
                documents=[c.text for c in new_chunks],
                metadatas=[
                    {
                        "doc_id": c.doc_id,
                        "title": c.title,
                        "source": c.source,
                        "chunk_index": c.chunk_index,
                        "start_char": c.start_char,
                        "end_char": c.end_char,
                        "strategy": c.strategy,
                    }
                    for c in new_chunks
                ],
            )
            self.stats.chunks_added_via_ingestion += len(new_chunks)
            # The corpus changed: any cached answer computed before this
            # ingest could now be stale (a better-grounded answer may now
            # exist, or a previously-refused question might now pass the
            # guardrails). Clearing is the honest, simple choice over
            # trying to selectively invalidate only "affected" entries.
            self._cache.clear()

        return result

    def cache_stats(self) -> dict:
        return self._cache.stats().to_dict()

    def close(self) -> None:
        self._guarded._pipeline.close()  # noqa: SLF001
        self._cache.close()
        if self._server_thread is not None:
            self._server_thread.shutdown()
            self._server_thread = None

    def __enter__(self) -> CapstoneRagPipeline:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


__all__ = [
    "INGESTION_DLQ_NAME",
    "INGESTION_QUEUE_NAME",
    "CapstoneRagPipeline",
    "CapstoneStats",
    "DocumentValidationError",
    "SqsClientError",
]
