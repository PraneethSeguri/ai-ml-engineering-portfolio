"""A real `langchain_core.language_models.chat_models.BaseChatModel`-shaped
wrapper around Milestone 18's already-tested `ExtractiveAnswerGenerator`.

Real LangChain chat models return an `AIMessage` from `.invoke()`, not a bare
string -- `.content` holds the generated text, and `.additional_kwargs` is
real LangChain's own documented place for backend-specific extra data that
doesn't fit the universal `content` field (real-world example: OpenAI's tool
calls or function-call arguments live in a chat model's
`additional_kwargs["tool_calls"]`, not in `content`). This module reuses
that exact mechanism for this project's own backend-specific extras --
`sources`, `grounded`, and the raw `context_chunks` used -- which is a real,
idiomatic LangChain pattern, not an invented field.

**Why an *extractive* "chat model" and not a real generative one:**
Milestone 18 already established, with a real, verified network check, that
no installable local model (`transformers`/`torch`/`llama-cpp-python`) and
no reachable hosted LLM API exist in this account, and documented the
honest choice to generate answers by extracting and citing real retrieved
sentences rather than free-generating with the from-scratch n-gram model
(which produces locally-plausible-but-incoherent text with no mechanism to
stay grounded). That finding and that choice both carry forward unchanged
into this milestone's LangChain-shaped rebuild -- re-verified at the top of
this project's own demo script rather than assumed stale.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M08_ROOT = _PORTFOLIO_ROOT / "08-local-llm-generation"

if str(_M08_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_M08_ROOT / "src"))

from answer_generator import ExtractiveAnswerGenerator  # noqa: E402
from documents import Document  # noqa: E402
from runnables import Runnable  # noqa: E402


@dataclass
class AIMessage:
    """The real `langchain_core.messages.AIMessage` shape, trimmed to the
    two fields this project actually uses."""

    content: str
    additional_kwargs: dict = field(default_factory=dict)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        preview = self.content[:40]
        return f"AIMessage(content={preview!r}..., additional_kwargs={list(self.additional_kwargs)})"


class ExtractiveChatModel(Runnable[dict, AIMessage]):
    """Expects `invoke()`'s input to be a dict with `"question": str` and
    `"context": list[Document]` (the shape this project's chain assembles in
    `chain.py` -- documented there as a deliberate, named deviation from a
    *pure* string-only chat-model input, because a real extractive backend
    needs the retrieved documents' structure, not just a flattened prompt
    string, to stay grounded and cite correctly; see this project's README
    "Trade-offs" section)."""

    def __init__(self, generator: ExtractiveAnswerGenerator) -> None:
        self._generator = generator

    def invoke(self, input: dict) -> AIMessage:  # noqa: A002
        question = input["question"]
        docs: list[Document] = input["context"]
        context_chunks = [
            {
                "text": d.page_content,
                "source": d.metadata.get("citation", "unknown"),
                "doc_id": d.metadata.get("doc_id"),
                "distance": d.metadata.get("distance"),
            }
            for d in docs
        ]
        result = self._generator.generate(question, context_chunks)
        return AIMessage(
            content=result.answer,
            additional_kwargs={
                "sources": result.sources,
                "supporting_sentences": result.supporting_sentences,
                "grounded": result.grounded,
                "context_chunks": context_chunks,
            },
        )

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return "ExtractiveChatModel(backend='extractive_tfidf')"


__all__ = ["AIMessage", "ExtractiveChatModel"]
