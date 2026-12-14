"""A real `langchain_core.output_parsers.StrOutputParser` reimplementation:
the simplest, most-used real LangChain output parser, which just coerces
whatever the model step returned into a plain string. In real LangChain this
handles both a raw string (a plain completion-style LLM) and a chat
`AIMessage` object (a chat-style LLM, by reading `.content`); this
reimplementation matches both of those real call shapes.
"""
from __future__ import annotations

from runnables import Runnable


class StrOutputParser(Runnable[object, str]):
    def invoke(self, input: object) -> str:  # noqa: A002
        if isinstance(input, str):
            return input
        content = getattr(input, "content", None)
        if content is not None:
            return str(content)
        return str(input)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return "StrOutputParser()"


__all__ = ["StrOutputParser"]
