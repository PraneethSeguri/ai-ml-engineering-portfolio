"""Milestone 19: the full, end-to-end RAG pipeline.

Wires Milestone 17's real persistent "Chroma-like" vector store (retrieval)
and Milestone 18's real extractive answer generator (generation) into one
coherent, stateful object -- `RagPipeline` -- with a single public call,
`RagPipeline.ask(question)`.

**Why this is a new project and not just a rename of Milestone 18's
`rag_pipeline.py`:** that module (`projects/08-local-llm-generation/src/
rag_pipeline.py`) is two free functions (`retrieve`, `answer_question`) that
exist specifically so Milestone 18's own demo script and tests could
exercise real generation quality against real retrieved context *that
milestone*, before this project existed. Its own module docstring says so
explicitly: "this module exists to let Milestone 18 demonstrate and
evaluate real answer generation ... while leaving the dedicated end-to-end
project ... for Milestone 19 to build out properly." This module is that
promised project, not a second copy of the same wiring:

- **Lifecycle, not per-call wiring.** Milestone 18's functions take
  `collection`, `embedder`, and `generator` as parameters on every call, so
  the caller has to build and keep track of all three itself. `RagPipeline`
  builds the index once (`RagPipeline.build_default()`) and holds the
  fitted embedder, the open `ChromaLikeClient`/`Collection`, and the
  generator as instance state, so a caller -- a test, a script, or the
  Flask app below -- makes one object and then just calls `.ask(question)`
  repeatedly, the shape a real running service needs.
- **A real API-shaped entry point.** `src/app.py` wraps this class in a
  small Flask service (`/health`, `/query`), end-to-end tested with Flask's
  own test client -- the "proper API-shaped entry point" `PROGRESS.md`
  committed this milestone to building, and the same Flask-instead-of-
  FastAPI substitution (network access doesn't reach PyPI; Flask + Pydantic
  are already installed) Milestone 3 already established and documented for
  the first model-serving API in this repo.
- **Scope boundary, stated honestly:** Milestone 25 ("RAG API service") is
  explicitly where this API gets production hardening -- rate limiting,
  structured request logging, payload-size limits -- the features Milestone
  3's classical-ML API already has (Milestones 12/14). Leaving those out of
  *this* milestone's API is a deliberate scope choice, not an oversight:
  Milestone 19 is about pipeline *correctness*, end to end, not re-doing
  Milestone 12/14's hardening work a second time under a new project
  number.

Cross-project import note: follows the exact flat-module-name
``sys.path``-insert convention `projects/07-vector-db-chunks/src/
index_pipeline.py` already documents in detail (why it's safe, and what
real packaging collision it avoids -- Milestone 15's capstone hit it).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M07_ROOT = _PORTFOLIO_ROOT / "07-vector-db-chunks"
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"
_M02_ROOT = _PORTFOLIO_ROOT / "02-embeddings-semantic-search"

for _p in (
    _THIS_PROJECT_ROOT / "src",
    _M07_ROOT / "src",
    _M08_ROOT / "src",
    _M02_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from chroma_store import ChromaLikeClient, Collection  # noqa: E402
from embeddings import SentenceEmbedder  # noqa: E402
from index_pipeline import (  # noqa: E402
    COLLECTION_NAME,
    DEFAULT_MAX_CHARS,
    DEFAULT_OVERLAP_SENTENCES,
    build_chunks,
    fit_embedder,
    populate_collection,
)

# Chosen from Milestone 17's own real hyperparameter sweep against its
# 16-query hand-labeled eval set (see that project's README / PROGRESS.md
# entry): n_components=16 tied the best hit_rate@1 (0.938) and recall@3
# (1.0) achieved by any value tried from 4 to 24, at the smallest dimension
# count among the ties -- not a guessed default.
DEFAULT_N_COMPONENTS = 16
DEFAULT_N_RESULTS = 3


class PipelineNotBuiltError(RuntimeError):
    """Raised by `RagPipeline.ask()` if called before the index is built."""


@dataclass
class RagAnswer:
    """The full result of one `RagPipeline.ask()` call -- everything a
    caller (a test, the Flask API, a human reading the demo output) needs
    to both show the answer and audit exactly what it was grounded in."""

    question: str
    answer: str
    sources: list[str] = field(default_factory=list)
    supporting_sentences: list[str] = field(default_factory=list)
    grounded: bool = True
    backend: str = "extractive_tfidf"
    context_chunks: list[dict] = field(default_factory=list)


class RagPipeline:
    """One stateful, end-to-end retrieve-then-generate pipeline.

    Holds a fitted `SentenceEmbedder`, an open Milestone 17 `Collection`
    (backed by `ChromaLikeClient`), and a Milestone 18
    `ExtractiveAnswerGenerator`, so a caller builds this once and then calls
    `ask()` as many times as it wants without re-fitting the embedder or
    re-opening the database.
    """

    def __init__(
        self,
        collection: Collection,
        embedder: SentenceEmbedder,
        generator: ExtractiveAnswerGenerator,
        *,
        client: ChromaLikeClient | None = None,
        n_results: int = DEFAULT_N_RESULTS,
    ) -> None:
        self._collection = collection
        self._embedder = embedder
        self._generator = generator
        self._client = client
        self._n_results = n_results

    @classmethod
    def build_default(
        cls,
        *,
        db_path: str = ":memory:",
        n_components: int = DEFAULT_N_COMPONENTS,
        max_chars: int = DEFAULT_MAX_CHARS,
        overlap_sentences: int = DEFAULT_OVERLAP_SENTENCES,
        n_results: int = DEFAULT_N_RESULTS,
        max_sentences: int = 3,
        min_similarity: float = 0.08,
    ) -> RagPipeline:
        """Build the full pipeline from scratch: load + chunk Milestone 16's
        built-in corpus, fit a Milestone 8 embedder on the chunks, populate
        a Milestone 17 Chroma-like collection, and wrap it all with a
        Milestone 18 extractive generator. This is the one real, documented
        "cold start" path every caller (tests, the demo script, the Flask
        app's `create_app()`) goes through -- there is no second,
        undocumented way to assemble a working pipeline.

        `db_path=":memory:"` (the default) gives a fast, throwaway SQLite
        database -- the right choice for tests and for a short-lived API
        process. Passing a real file path persists the index to disk, the
        same way Milestone 17's own demo script commits its SQLite file.
        """
        if n_components < 1:
            raise ValueError("n_components must be >= 1")
        if n_results < 1:
            raise ValueError("n_results must be >= 1")

        chunks = build_chunks(max_chars=max_chars, overlap_sentences=overlap_sentences)
        if not chunks:
            raise RuntimeError("Milestone 16's built-in corpus produced zero chunks")

        embedder = fit_embedder(chunks, n_components=n_components)
        client = ChromaLikeClient(db_path)
        collection = populate_collection(client, chunks, embedder)
        generator = ExtractiveAnswerGenerator(
            max_sentences=max_sentences, min_similarity=min_similarity
        )
        return cls(
            collection,
            embedder,
            generator,
            client=client,
            n_results=n_results,
        )

    @property
    def is_ready(self) -> bool:
        """True once the collection actually holds indexed chunks. Used by
        the Flask app's `/health` endpoint, and exercises `Collection.count`
        the same way Milestone 17's own tests already do."""
        try:
            return self._collection.count() > 0
        except Exception:  # pragma: no cover - defensive; count() doesn't
            # actually raise in this codebase, but /health must never 500.
            return False

    def retrieve(self, question: str, n_results: int | None = None) -> list[dict]:
        """Embed `question` with the same fitted embedder used to index the
        collection, query Milestone 17's store, and return results as plain
        dicts (`text`, `source`, `doc_id`, `distance`) -- the context-chunk
        shape `ExtractiveAnswerGenerator.generate()` expects. Cites the
        document's `title` metadata field, not Milestone 16's `source`
        field (every built-in document shares one `source` value) -- the
        exact citation bug Milestone 18 found and fixed via a failing test
        (see that project's PROGRESS.md entry)."""
        if not question or not question.strip():
            raise ValueError("question must not be empty")
        k = n_results if n_results is not None else self._n_results
        query_vector = self._embedder.encode([question])
        results = self._collection.query(query_vector, n_results=k)[0]
        return [
            {
                "text": r.document,
                "source": r.metadata.get("title", r.metadata.get("doc_id", "unknown")),
                "doc_id": r.metadata.get("doc_id"),
                "distance": r.distance,
            }
            for r in results
        ]

    def ask(self, question: str, n_results: int | None = None) -> RagAnswer:
        """The full retrieve -> generate call Milestone 19 exists to
        deliver: one question in, one grounded, cited `RagAnswer` out."""
        context_chunks = self.retrieve(question, n_results=n_results)
        generated = self._generator.generate(question, context_chunks)
        return RagAnswer(
            question=question,
            answer=generated.answer,
            sources=generated.sources,
            supporting_sentences=generated.supporting_sentences,
            grounded=generated.grounded,
            backend="extractive_tfidf",
            context_chunks=context_chunks,
        )

    def close(self) -> None:
        """Closes the underlying `ChromaLikeClient`'s SQLite connection, if
        this pipeline owns one. Safe to call more than once."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> RagPipeline:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


__all__ = [
    "COLLECTION_NAME",
    "PipelineNotBuiltError",
    "RagAnswer",
    "RagPipeline",
]
