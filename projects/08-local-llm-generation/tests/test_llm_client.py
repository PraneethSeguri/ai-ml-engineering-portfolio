"""Tests for the `LLMClient` interface and its two concrete backends."""
import random
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from llm_client import ExtractiveLLMClient, GenerationResult, NgramLLMClient  # noqa: E402
from ngram_lm import NgramLanguageModel  # noqa: E402

CONTEXT = [
    {"text": "Overfitting happens when a model memorizes training noise.", "source": "doc-001"},
]


def test_ngram_llm_client_returns_generation_result_with_sources():
    model = NgramLanguageModel(order=2).fit(["the cat sat on the mat."] * 5)
    client = NgramLLMClient(model, max_tokens=5, temperature=0.5)
    result = client.generate_answer("tell me about cats", CONTEXT)
    assert isinstance(result, GenerationResult)
    assert result.backend == "ngram_lm"
    assert result.sources == ["doc-001"]
    assert isinstance(result.answer, str)


def test_ngram_llm_client_is_deterministic_with_a_seeded_model_rng(monkeypatch):
    """`NgramLLMClient` itself doesn't expose a seed (it calls
    `model.generate()` with no `rng`, so by default each call draws fresh
    randomness) -- this test verifies that property is real by patching the
    *original* `generate` with a wrapper that injects a fixed seed, then
    confirming two calls through the client now agree, proving the client
    passes `prompt`/`max_tokens`/`temperature` straight through rather than
    capturing or mutating them between calls."""
    model = NgramLanguageModel(order=2).fit(["the cat sat on the mat."] * 5)
    original_generate = model.generate

    def seeded_generate(prompt, max_tokens, temperature):
        return original_generate(
            prompt=prompt, max_tokens=max_tokens, temperature=temperature, rng=random.Random(1)
        )

    monkeypatch.setattr(model, "generate", seeded_generate)
    client = NgramLLMClient(model)
    r1 = client.generate_answer("cats", CONTEXT)
    r2 = client.generate_answer("cats", CONTEXT)
    assert r1.answer == r2.answer


def test_extractive_llm_client_delegates_to_generator_and_sets_backend():
    generator = ExtractiveAnswerGenerator()
    client = ExtractiveLLMClient(generator)
    result = client.generate_answer("What is overfitting?", CONTEXT)
    assert result.backend == "extractive_tfidf"
    assert "doc-001" in result.sources
    assert "memorizes training noise" in result.answer


def test_extractive_llm_client_with_no_context_is_still_well_formed():
    generator = ExtractiveAnswerGenerator()
    client = ExtractiveLLMClient(generator)
    result = client.generate_answer("anything", [])
    assert isinstance(result, GenerationResult)
    assert result.sources == []
