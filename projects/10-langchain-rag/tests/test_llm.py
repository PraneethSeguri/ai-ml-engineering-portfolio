"""Tests for `ExtractiveChatModel`, the real Milestone 18 generator wrapped
in a real `langchain_core`-shaped chat-model call (`AIMessage` out)."""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
M08_ROOT = PROJECT_ROOT.parent / "08-local-llm-generation"

for p in (PROJECT_ROOT / "src", M08_ROOT / "src"):
    sys.path.insert(0, str(p))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from documents import Document  # noqa: E402
from llm import AIMessage, ExtractiveChatModel  # noqa: E402

CONTEXT_DOCS = [
    Document(
        page_content="Overfitting happens when a model memorizes noise. "
        "A held-out validation set reveals the problem.",
        metadata={"doc_id": "d1", "citation": "Overfitting"},
    ),
]


def test_invoke_returns_ai_message():
    model = ExtractiveChatModel(ExtractiveAnswerGenerator())
    msg = model.invoke({"question": "What is overfitting?", "context": CONTEXT_DOCS})
    assert isinstance(msg, AIMessage)
    assert isinstance(msg.content, str)
    assert len(msg.content) > 0


def test_additional_kwargs_carries_sources_and_grounded_flag():
    model = ExtractiveChatModel(ExtractiveAnswerGenerator())
    msg = model.invoke({"question": "What is overfitting?", "context": CONTEXT_DOCS})
    assert "Overfitting" in msg.additional_kwargs["sources"]
    assert msg.additional_kwargs["grounded"] is True


def test_answer_is_verbatim_substring_of_real_retrieved_context():
    """No-hallucination check: every supporting sentence must actually
    appear in the real context passed in, word for word."""
    model = ExtractiveChatModel(ExtractiveAnswerGenerator())
    msg = model.invoke({"question": "What is overfitting?", "context": CONTEXT_DOCS})
    full_context = " ".join(d.page_content for d in CONTEXT_DOCS)
    for sentence in msg.additional_kwargs["supporting_sentences"]:
        assert sentence.strip() in full_context


def test_no_relevant_context_produces_ungrounded_honest_answer():
    model = ExtractiveChatModel(ExtractiveAnswerGenerator())
    msg = model.invoke({"question": "What is the capital of France?", "context": CONTEXT_DOCS})
    # The extractive generator should not fabricate an answer about Overfitting
    # being relevant to an unrelated question -- either empty/ungrounded.
    assert msg.additional_kwargs["grounded"] is False or msg.content == ""


def test_is_a_runnable_and_composes_with_pipe():
    from output_parsers import StrOutputParser

    model = ExtractiveChatModel(ExtractiveAnswerGenerator())
    chain = model | StrOutputParser()
    result = chain.invoke({"question": "What is overfitting?", "context": CONTEXT_DOCS})
    assert isinstance(result, str)
