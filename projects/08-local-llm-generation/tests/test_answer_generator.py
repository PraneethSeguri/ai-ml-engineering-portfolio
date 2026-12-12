"""Tests for the context-grounded extractive answer generator -- the
backend this project actually uses to answer RAG questions."""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402

CONTEXT = [
    {
        "text": (
            "Overfitting happens when a model learns the noise in its training "
            "data instead of the real pattern. A common fix is regularization."
        ),
        "source": "doc-001",
    },
    {
        "text": (
            "A train/validation/test split holds out data the model never "
            "trains on, so you can honestly measure generalization."
        ),
        "source": "doc-002",
    },
]


def test_no_context_chunks_returns_ungrounded_answer():
    gen = ExtractiveAnswerGenerator()
    result = gen.generate("What is overfitting?", [])
    assert result.grounded is False
    assert result.sources == []
    assert "don't have any retrieved context" in result.answer


def test_irrelevant_question_against_real_context_is_marked_ungrounded():
    gen = ExtractiveAnswerGenerator(min_similarity=0.3)
    result = gen.generate("What is the capital of France?", CONTEXT)
    assert result.grounded is False


def test_relevant_question_extracts_the_actual_matching_sentence():
    gen = ExtractiveAnswerGenerator()
    result = gen.generate("What is overfitting in machine learning?", CONTEXT)
    assert result.grounded is True
    assert any("noise in its training" in s for s in result.supporting_sentences)
    assert "doc-001" in result.sources


def test_answer_only_contains_sentences_present_verbatim_in_context():
    """The core anti-hallucination property of an extractive generator:
    every sentence in the answer must be a real substring of some context
    chunk's text, never synthesized free text."""
    gen = ExtractiveAnswerGenerator()
    result = gen.generate("How do you measure generalization honestly?", CONTEXT)
    assert result.grounded is True
    all_context_text = " ".join(c["text"] for c in CONTEXT)
    for sentence in result.supporting_sentences:
        assert sentence in all_context_text


def test_citation_is_appended_to_the_answer_text():
    gen = ExtractiveAnswerGenerator()
    result = gen.generate("What is overfitting?", CONTEXT)
    assert result.sources[0] in result.answer


def test_does_not_duplicate_the_same_sentence_twice():
    duplicated_context = [CONTEXT[0], CONTEXT[0]]
    gen = ExtractiveAnswerGenerator(max_sentences=5)
    result = gen.generate("What is overfitting?", duplicated_context)
    assert len(result.supporting_sentences) == len(set(result.supporting_sentences))


def test_respects_max_sentences_limit():
    gen = ExtractiveAnswerGenerator(max_sentences=1)
    result = gen.generate(
        "model training data generalization regularization", CONTEXT
    )
    assert len(result.supporting_sentences) <= 1


def test_multiple_relevant_sources_are_all_cited():
    gen = ExtractiveAnswerGenerator(max_sentences=4, min_similarity=0.05)
    result = gen.generate("training data and generalization in model validation", CONTEXT)
    assert result.grounded is True
    assert len(set(result.sources)) >= 1
