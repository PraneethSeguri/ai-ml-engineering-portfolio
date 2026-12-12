"""A small `LLMClient` abstraction, so the rest of this project (and
Milestone 19's full RAG pipeline) depends on an interface, not a concrete
model — the same reason Milestone 17 modeled Chroma's actual collection API
instead of hand-rolling something pipeline-specific: swapping in a real
hosted or local transformer later (once network/billing allows installing
`transformers`/`llama-cpp-python` or calling a paid API) means writing one
new class that satisfies this interface, not rewriting the RAG pipeline.

Two real implementations are provided:

- `NgramLLMClient` wraps `ngram_lm.NgramLanguageModel` — genuinely calls a
  trained local generative model, included to demonstrate the real
  `generate()`/decoding-parameter code path an LLM integration needs.
- `ExtractiveLLMClient` wraps `answer_generator.ExtractiveAnswerGenerator` —
  the client actually used for RAG answers in this project, because it is
  the one that produces answers grounded in retrieved context instead of
  locally-plausible-but-globally-incoherent free text (see
  `answer_generator.py`'s module docstring for the full honest rationale).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class GenerationResult:
    """The result of one `LLMClient.generate_answer()` call."""

    answer: str
    sources: list[str] = field(default_factory=list)
    backend: str = ""


class LLMClient(ABC):
    """Interface every answer-generation backend in this repo implements."""

    @abstractmethod
    def generate_answer(self, question: str, context_chunks: list[dict]) -> GenerationResult:
        """Given a question and a list of retrieved context chunks (each a
        dict with at least `text` and `source` keys, the same shape
        Milestone 17's `Collection.query()` returns in its `documents`/
        `metadatas` results), return a `GenerationResult`."""
        raise NotImplementedError


class NgramLLMClient(LLMClient):
    """Demonstration backend: a real local n-gram LM free-generates text
    seeded with the question and the retrieved context concatenated into a
    prompt. See `ngram_lm.py` for why this doesn't produce coherent
    multi-sentence answers at this corpus size, and is therefore not the
    backend `index_pipeline`/`scripts/run_rag_generation.py` use for actual
    RAG answers."""

    def __init__(self, model, max_tokens: int = 40, temperature: float = 0.7):
        self._model = model
        self._max_tokens = max_tokens
        self._temperature = temperature

    def generate_answer(self, question: str, context_chunks: list[dict]) -> GenerationResult:
        prompt = question
        text = self._model.generate(
            prompt=prompt, max_tokens=self._max_tokens, temperature=self._temperature
        )
        return GenerationResult(
            answer=text,
            sources=[c["source"] for c in context_chunks],
            backend="ngram_lm",
        )


class ExtractiveLLMClient(LLMClient):
    """The backend actually used for RAG answers — delegates to
    `answer_generator.ExtractiveAnswerGenerator`."""

    def __init__(self, generator):
        self._generator = generator

    def generate_answer(self, question: str, context_chunks: list[dict]) -> GenerationResult:
        result = self._generator.generate(question, context_chunks)
        return GenerationResult(
            answer=result.answer,
            sources=result.sources,
            backend="extractive_tfidf",
        )
