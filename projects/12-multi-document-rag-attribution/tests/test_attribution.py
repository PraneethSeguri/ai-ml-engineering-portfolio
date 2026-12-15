"""Unit tests for `generate_attributed_answer` (Milestone 23's new grouping
/ attribution layer) using small, fully controlled synthetic context
chunks -- no real pipeline involved, so these tests isolate the grouping
logic itself from retrieval or embedding behavior.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from attribution import (  # noqa: E402
    AttributedAnswer,
    SourceAttribution,
    generate_attributed_answer,
)

# Two small, hand-written "documents" whose sentences we can score by hand:
# both contain the word "overfitting", so a question about overfitting will
# genuinely draw on both.
_CHUNK_A = {
    "text": (
        "Overfitting happens when a model memorizes noise in training data. "
        "A good model generalizes to new, unseen data instead."
    ),
    "source": "Doc A Title",
    "doc_id": "doc-a",
    "distance": 0.1,
}
_CHUNK_B = {
    "text": (
        "Regularization is one common technique to reduce overfitting. "
        "Dropout is another regularization technique used in neural networks."
    ),
    "source": "Doc B Title",
    "doc_id": "doc-b",
    "distance": 0.2,
}
_CHUNK_C_UNRELATED = {
    "text": "The weather today is sunny with a light breeze from the west.",
    "source": "Doc C Title",
    "doc_id": "doc-c",
    "distance": 0.9,
}


def test_empty_context_chunks_is_not_grounded() -> None:
    result = generate_attributed_answer("What is overfitting?", [])
    assert isinstance(result, AttributedAnswer)
    assert result.grounded is False
    assert result.attributions == []
    assert result.document_count == 0
    assert result.is_multi_document is False


def test_single_document_question_is_not_multi_document() -> None:
    result = generate_attributed_answer("What is overfitting?", [_CHUNK_A])
    assert result.grounded is True
    assert result.document_count == 1
    assert result.is_multi_document is False
    assert result.attributions[0].doc_id == "doc-a"


def test_cross_document_question_groups_by_doc_id() -> None:
    result = generate_attributed_answer(
        "How can overfitting be reduced with regularization?",
        [_CHUNK_A, _CHUNK_B],
        max_sentences=4,
    )
    assert result.grounded is True
    assert result.document_count == 2
    assert result.is_multi_document is True

    doc_ids = {a.doc_id for a in result.attributions}
    assert doc_ids == {"doc-a", "doc-b"}


def test_every_attributed_sentence_appears_verbatim_in_its_claimed_source() -> None:
    """The real correctness property this whole project exists to prove:
    no sentence is ever attributed to the wrong document."""
    chunks_by_doc_id = {"doc-a": _CHUNK_A, "doc-b": _CHUNK_B, "doc-c": _CHUNK_C_UNRELATED}
    result = generate_attributed_answer(
        "How can overfitting be reduced with regularization?",
        [_CHUNK_A, _CHUNK_B, _CHUNK_C_UNRELATED],
        max_sentences=10,
        min_similarity=0.0,
    )
    for attribution in result.attributions:
        source_text = chunks_by_doc_id[attribution.doc_id]["text"]
        for sentence in attribution.sentences:
            assert sentence in source_text, (
                f"sentence {sentence!r} attributed to {attribution.doc_id} "
                f"is not actually present in that document's text"
            )


def test_no_sentence_appears_under_more_than_one_attribution() -> None:
    result = generate_attributed_answer(
        "How can overfitting be reduced with regularization?",
        [_CHUNK_A, _CHUNK_B],
        max_sentences=10,
        min_similarity=0.0,
    )
    all_sentences = [s for a in result.attributions for s in a.sentences]
    assert len(all_sentences) == len(set(all_sentences))


def test_attributions_sorted_by_top_relevance_descending() -> None:
    result = generate_attributed_answer(
        "How can overfitting be reduced with regularization?",
        [_CHUNK_A, _CHUNK_B],
        max_sentences=10,
        min_similarity=0.0,
    )
    scores = [a.top_relevance for a in result.attributions]
    assert scores == sorted(scores, reverse=True)


def test_min_similarity_threshold_excludes_irrelevant_chunk() -> None:
    result = generate_attributed_answer(
        "What is overfitting?",
        [_CHUNK_A, _CHUNK_C_UNRELATED],
        min_similarity=0.08,
    )
    doc_ids = {a.doc_id for a in result.attributions}
    assert "doc-c" not in doc_ids


def test_fully_irrelevant_context_is_not_grounded() -> None:
    result = generate_attributed_answer(
        "What is overfitting?",
        [_CHUNK_C_UNRELATED],
        min_similarity=0.08,
    )
    assert result.grounded is False
    assert result.attributions == []


def test_max_sentences_caps_total_selected_sentences() -> None:
    result = generate_attributed_answer(
        "How can overfitting be reduced with regularization?",
        [_CHUNK_A, _CHUNK_B],
        max_sentences=1,
        min_similarity=0.0,
    )
    total_sentences = sum(a.sentence_count for a in result.attributions)
    assert total_sentences == 1


def test_source_attribution_to_dict_shape() -> None:
    attribution = SourceAttribution(
        doc_id="doc-a",
        title="Doc A Title",
        sentences=["First sentence.", "Second sentence."],
        top_relevance=0.5,
        mean_relevance=0.4,
    )
    as_dict = attribution.to_dict()
    assert as_dict == {
        "doc_id": "doc-a",
        "title": "Doc A Title",
        "sentences": ["First sentence.", "Second sentence."],
        "sentence_count": 2,
        "top_relevance": 0.5,
        "mean_relevance": 0.4,
    }


def test_attributed_answer_to_dict_shape_is_json_ready() -> None:
    result = generate_attributed_answer(
        "How can overfitting be reduced with regularization?",
        [_CHUNK_A, _CHUNK_B],
    )
    as_dict = result.to_dict()
    assert set(as_dict.keys()) == {
        "question",
        "answer",
        "grounded",
        "backend",
        "document_count",
        "is_multi_document",
        "sources",
    }
    assert as_dict["document_count"] == len(as_dict["sources"])
    assert as_dict["is_multi_document"] == (as_dict["document_count"] > 1)
    for source in as_dict["sources"]:
        assert set(source.keys()) == {
            "doc_id",
            "title",
            "sentences",
            "sentence_count",
            "top_relevance",
            "mean_relevance",
        }


def test_doc_id_falls_back_to_source_when_missing() -> None:
    chunk_without_doc_id = {
        "text": "Overfitting is a real problem in machine learning models.",
        "source": "Some Title",
        "doc_id": None,
    }
    result = generate_attributed_answer("overfitting", [chunk_without_doc_id])
    assert result.attributions[0].doc_id == "Some Title"
