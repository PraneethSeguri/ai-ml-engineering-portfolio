"""Milestone 30 -- Phase 2 capstone: cross-project import wiring.

This is the single place that knows the real on-disk layout of every
Milestone 16-29 project this capstone combines. Every other module in
this project imports *through* this one, the same discipline
`projects/14-rag-api-service/src/engine_access.py` already established for
Milestone 25 (itself combining Milestones 19/21) -- this file just has a
longer list of projects behind it, because this milestone's job is to
combine *all* of Phase 2, not two sibling engines.

Flat-module ``sys.path``-insert convention (documented in detail by
`projects/07-vector-db-chunks/src/index_pipeline.py` and reused unchanged
by every Phase 2 project since): each dependency project's `src`/`data`
directory is added to `sys.path` and its modules imported by their own
flat top-level name (`chunker`, `loader`, `embeddings`, `chroma_store`,
...), never as `import src.chunker` -- except Milestone 26's SQS project
and Milestone 03's/classical-ML project's `service` package, which *are*
real Python packages (`src/__init__.py` present) and are imported by
their project-root-relative dotted path instead, exactly as their own
test suites already do. The two styles don't collide: the packages this
capstone imports as dotted paths are never also flattened onto
`sys.path` by name here.

One new wrinkle this capstone introduces and must get right: *this
project's own* `src/` directory must never itself be mistaken for
Milestone 26's `src` package. It isn't -- this project's modules
(`capstone_pipeline`, `app`) are imported by their own flat names (see
`pipeline_access`-style convention above), and this project's `src/`
directory is never inserted as a package root, only as a plain
``sys.path`` directory, so `sys.modules["src"]` is always and only
Milestone 26's package once that import runs.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent

_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"  # service.* (rate limit, logging)
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"  # embeddings
_M06_ROOT = _PORTFOLIO_ROOT / "06-document-ingestion-chunking"  # loader, chunker, corpus
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"  # chroma_store, index_pipeline
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"  # answer_generator
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"  # pipeline (RagPipeline)
_M13_ROOT = _PORTFOLIO_ROOT / "13-caching-layer"  # sqlite_cache
_M15_ROOT = _PORTFOLIO_ROOT / "15-aws-sqs-ingestion-queue"  # src.* package (dotted import)
_M18_ROOT = _PORTFOLIO_ROOT / "18-rag-guardrails"  # guardrails

for _p in (
    _M02_ROOT / "src",
    _M06_ROOT / "src",
    _M06_ROOT / "data",
    _M07_ROOT / "src",
    _M08_ROOT / "src",
    _M09_ROOT / "src",
    _M13_ROOT / "src",
    _M18_ROOT / "src",
    _M01_ROOT,  # so `service.middleware` / `service.logging_config` resolve
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

# Milestone 26's SQS project is a real package (`src/__init__.py`), so it is
# imported by its project-root-relative dotted path, with that root
# inserted *last* and at the *front* of sys.path right before the import,
# so `import src...` below binds to Milestone 26's `src` package and not
# some other project's.
if str(_M15_ROOT) not in sys.path:
    sys.path.insert(0, str(_M15_ROOT))

# Everything else, flat-module style (no risk of a second `src` binding
# since none of these are imported as `src.<name>`).
from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from chroma_store import ChromaLikeClient, Collection  # noqa: E402
from chunker import Chunk, chunk_by_sentences  # noqa: E402
from embeddings import EmbedderNotFittedError, SentenceEmbedder  # noqa: E402
from guardrails import (  # noqa: E402
    DEFAULT_MIN_TOP_SIMILARITY,
    DEFAULT_MIN_VOCAB_OVERLAP_RATIO,
    REFUSAL_MESSAGE,
    GuardedAnswer,
    GuardrailCheckResult,
    GuardrailedRagPipeline,
    GuardrailReport,
)
from index_pipeline import (  # noqa: E402
    COLLECTION_NAME,
    DEFAULT_MAX_CHARS,
    DEFAULT_OVERLAP_SENTENCES,
    build_chunks,
    fit_embedder,
    populate_collection,
)
from loader import load_builtin_corpus  # noqa: E402
from pipeline import RagAnswer, RagPipeline  # noqa: E402
from service.logging_config import configure_logging, monotonic_ms, new_request_id  # noqa: E402
from service.middleware import RateLimiter, RateLimitExceededError  # noqa: E402
from sqlite_cache import SqliteCache  # noqa: E402
from src.ingestion_queue_workflow import (  # noqa: E402
    ConsumeResult,
    enqueue_documents,
    process_available_messages,
    run_consumer_until_drained,
)
from src.queue_access import Document, DocumentValidationError  # noqa: E402
from src.sqs_client import SqsClient, SqsClientError  # noqa: E402
from src.sqs_emulator import create_app as create_sqs_emulator_app  # noqa: E402

__all__ = [
    "COLLECTION_NAME",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_MIN_TOP_SIMILARITY",
    "DEFAULT_MIN_VOCAB_OVERLAP_RATIO",
    "DEFAULT_OVERLAP_SENTENCES",
    "REFUSAL_MESSAGE",
    "Chunk",
    "ChromaLikeClient",
    "Collection",
    "ConsumeResult",
    "Document",
    "DocumentValidationError",
    "EmbedderNotFittedError",
    "ExtractiveAnswerGenerator",
    "GuardedAnswer",
    "GuardrailCheckResult",
    "GuardrailReport",
    "GuardrailedRagPipeline",
    "RagAnswer",
    "RagPipeline",
    "RateLimitExceededError",
    "RateLimiter",
    "SentenceEmbedder",
    "SqliteCache",
    "SqsClient",
    "SqsClientError",
    "build_chunks",
    "chunk_by_sentences",
    "configure_logging",
    "create_sqs_emulator_app",
    "enqueue_documents",
    "fit_embedder",
    "load_builtin_corpus",
    "monotonic_ms",
    "new_request_id",
    "populate_collection",
    "process_available_messages",
    "run_consumer_until_drained",
]
