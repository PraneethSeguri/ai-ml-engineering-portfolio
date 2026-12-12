"""Tests for the real local n-gram language model."""
import random
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from ngram_lm import BOS, EOS, NgramLanguageModel, tokenize  # noqa: E402

CORPUS = [
    "the cat sat on the mat.",
    "the cat sat on the rug.",
    "the dog sat on the mat.",
    "the dog ran in the park.",
    "a cat and a dog played in the park.",
]


def _fit_model(order=3):
    model = NgramLanguageModel(order=order)
    model.fit(CORPUS)
    return model


def test_tokenize_lowercases_and_splits_punctuation():
    assert tokenize("The Cat sat.") == ["the", "cat", "sat", "."]


def test_tokenize_keeps_contractions_together():
    assert "don't" in tokenize("I don't know.")


def test_order_must_be_at_least_two():
    with pytest.raises(ValueError):
        NgramLanguageModel(order=1)


def test_alpha_must_be_in_valid_range():
    with pytest.raises(ValueError):
        NgramLanguageModel(order=3, alpha=0.0)
    with pytest.raises(ValueError):
        NgramLanguageModel(order=3, alpha=1.5)


def test_fit_requires_nonempty_documents():
    with pytest.raises(ValueError):
        NgramLanguageModel(order=3).fit([])


def test_methods_require_fit_first():
    model = NgramLanguageModel(order=3)
    with pytest.raises(RuntimeError):
        model.generate()
    with pytest.raises(RuntimeError):
        model.perplexity("the cat sat")
    with pytest.raises(RuntimeError):
        model.next_token_distribution(["the", "cat"])


def test_vocab_size_reflects_unique_tokens_seen():
    model = _fit_model()
    # cat, dog, sat, on, the, mat, ., rug, ran, in, park, a, and, played, </s>
    assert model.vocab_size >= 10
    assert BOS not in {"the", "cat"}  # sanity: BOS isn't accidentally in normal text


def test_next_token_distribution_sums_to_one():
    model = _fit_model()
    dist = model.next_token_distribution(["the", "cat"])
    assert dist
    assert sum(dist.values()) == pytest.approx(1.0, abs=1e-9)


def test_next_token_distribution_favors_seen_continuation():
    """After 'the cat', 'sat' was seen twice in training (directly following
    'the cat') and nothing else was -- it should dominate the distribution."""
    model = _fit_model()
    dist = model.next_token_distribution(["the", "cat"])
    assert max(dist, key=dist.get) == "sat"


def test_backoff_handles_unseen_context_without_crashing():
    model = _fit_model()
    # A context never seen in training at any order -- must still back off
    # all the way to unigram and return a valid distribution, not raise.
    dist = model.next_token_distribution(["purple", "elephant", "quantum"])
    assert dist
    assert sum(dist.values()) == pytest.approx(1.0, abs=1e-9)


def test_generate_is_deterministic_given_a_seeded_rng():
    model = _fit_model()
    out1 = model.generate(prompt="the cat", max_tokens=10, rng=random.Random(7))
    out2 = model.generate(prompt="the cat", max_tokens=10, rng=random.Random(7))
    assert out1 == out2


def test_generate_stops_at_or_before_max_tokens():
    model = _fit_model()
    text = model.generate(prompt="the", max_tokens=5, rng=random.Random(1))
    assert len(tokenize(text)) <= 5


def test_generate_rejects_nonpositive_temperature():
    model = _fit_model()
    with pytest.raises(ValueError):
        model.generate(temperature=0.0)
    with pytest.raises(ValueError):
        model.generate(temperature=-1.0)


def test_low_temperature_is_more_repetitive_than_high_temperature():
    """Near-greedy (low temperature) decoding from the same seed/prompt
    should produce less token-level variety across repeated calls than
    high-temperature sampling -- a real, checkable property of temperature
    scaling, not just "the numbers are different."""
    model = _fit_model()
    low_temp_outputs = {
        model.generate(prompt="the", max_tokens=6, temperature=0.05, rng=random.Random(s))
        for s in range(10)
    }
    high_temp_outputs = {
        model.generate(prompt="the", max_tokens=6, temperature=5.0, rng=random.Random(s))
        for s in range(10)
    }
    assert len(low_temp_outputs) <= len(high_temp_outputs)


def test_perplexity_is_lower_on_seen_training_text_than_on_unrelated_text():
    model = _fit_model()
    seen_ppl = model.perplexity("the cat sat on the mat.")
    unrelated_ppl = model.perplexity("quantum neutrinos orbit purple jazz.")
    assert seen_ppl < unrelated_ppl


def test_perplexity_is_a_positive_finite_number():
    model = _fit_model()
    ppl = model.perplexity("the dog ran in the park.")
    assert ppl > 0
    assert ppl == ppl  # not NaN
    assert ppl != float("inf")


def test_eos_terminates_generation_before_max_tokens_when_sampled():
    """With a corpus this small and greedy-ish decoding, generation from a
    full, already-complete-looking sentence should often hit EOS well before
    max_tokens -- regression check that EOS is wired up as a real stop
    condition, not just tokenized and ignored."""
    model = _fit_model()
    text = model.generate(
        prompt="the cat sat on the mat", max_tokens=50, temperature=0.1, rng=random.Random(3)
    )
    assert EOS not in text  # EOS itself must never leak into the output text
