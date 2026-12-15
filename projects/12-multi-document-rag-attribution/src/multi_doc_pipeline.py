"""Milestone 23: `MultiDocRagPipeline` -- the stateful object a caller (a
test, the demo script, or the Flask app below) actually builds once and
calls `.ask()` on repeatedly, the same lifecycle shape Milestone 19's
`RagPipeline` established, but returning the attributed answer this
project adds instead of a flattened one.

**Why `n_results` defaults higher here than Milestone 19's default of 3.**
Milestone 19 picked `n_results=3` for its own default retrieval depth.
This project's whole point is surfacing *multi-document* attribution, which
needs enough retrieved chunks for a genuinely cross-cutting question to
actually pull in more than one source document's chunks in the first
place -- at `n_results=3` a cross-cutting question can easily get crowded
out by three chunks from the single most similar document. `n_results=5`
is used as this project's own default (still well under the Flask schema's
`MAX_N_RESULTS=10` ceiling Milestone 19 already defined), and the real
effect of that choice is measured honestly in this project's own eval
script and README rather than assumed.
"""
from __future__ import annotations

from attribution import (
    DEFAULT_MAX_SENTENCES,
    DEFAULT_MIN_SIMILARITY,
    AttributedAnswer,
    generate_attributed_answer,
)
from pipeline_access import RagPipeline

DEFAULT_N_RESULTS = 5


class MultiDocRagPipeline:
    """Wraps a Milestone 19 `RagPipeline` (retrieval only -- this class
    never calls `RagPipeline.ask()`/the extractive generator it owns) and
    runs its own attributed-answer generation on top of the raw retrieved
    context chunks.
    """

    def __init__(
        self,
        pipeline: RagPipeline,
        *,
        max_sentences: int = DEFAULT_MAX_SENTENCES,
        min_similarity: float = DEFAULT_MIN_SIMILARITY,
        n_results: int = DEFAULT_N_RESULTS,
    ) -> None:
        self._pipeline = pipeline
        self._max_sentences = max_sentences
        self._min_similarity = min_similarity
        self._n_results = n_results

    @classmethod
    def build_default(
        cls,
        *,
        db_path: str = ":memory:",
        n_results: int = DEFAULT_N_RESULTS,
        max_sentences: int = DEFAULT_MAX_SENTENCES,
        min_similarity: float = DEFAULT_MIN_SIMILARITY,
    ) -> MultiDocRagPipeline:
        """The one real "cold start" path -- builds Milestone 19's full
        index (Milestone 16's corpus -> chunks -> Milestone 8 embedder ->
        Milestone 17 Chroma-like collection) via `RagPipeline.build_default`
        unchanged, then wraps it. There is no second, undocumented way to
        assemble this pipeline, matching Milestone 19's own stated
        convention."""
        pipeline = RagPipeline.build_default(db_path=db_path, n_results=n_results)
        return cls(
            pipeline,
            max_sentences=max_sentences,
            min_similarity=min_similarity,
            n_results=n_results,
        )

    @property
    def is_ready(self) -> bool:
        return self._pipeline.is_ready

    def ask(self, question: str, n_results: int | None = None) -> AttributedAnswer:
        k = n_results if n_results is not None else self._n_results
        context_chunks = self._pipeline.retrieve(question, n_results=k)
        return generate_attributed_answer(
            question,
            context_chunks,
            max_sentences=self._max_sentences,
            min_similarity=self._min_similarity,
        )

    def close(self) -> None:
        self._pipeline.close()

    def __enter__(self) -> MultiDocRagPipeline:
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


__all__ = ["DEFAULT_N_RESULTS", "MultiDocRagPipeline"]
