"""A real reimplementation of `langchain_core.prompts.PromptTemplate`'s
public shape: `PromptTemplate.from_template(template_string)`, `.format(**kwargs)`
returning the filled string, and `.invoke(dict)` (the `Runnable` entry point
every LCEL step needs) returning a `PromptValue`-shaped object whose
`.to_string()` gives the same filled string -- matching real LangChain's own
`PromptValue` wrapper, which exists so a prompt step's output can later be
fed to either a plain string-based LLM or a chat-message-based one without
the rest of the chain caring which.

Variable extraction is done with Python's own `string.Formatter`, the same
mechanism real LangChain's default (`f-string`) `PromptTemplate` uses under
the hood -- not a hand-rolled regex -- so `{question}`-style placeholders
behave exactly like real `str.format()` placeholders, including raising a
real `KeyError`-shaped error (re-raised here as `PromptInputError`) when a
required variable is missing from the input.
"""
from __future__ import annotations

import string
from dataclasses import dataclass

from runnables import Runnable


class PromptInputError(ValueError):
    """Raised when `.format()`/`.invoke()` is missing a required variable."""


@dataclass
class StringPromptValue:
    """The real `langchain_core.prompt_values.StringPromptValue` shape: a
    thin wrapper around the filled prompt string, with `.to_string()`
    matching the method name every real LangChain `PromptValue` exposes."""

    text: str

    def to_string(self) -> str:
        return self.text

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        return self.text


class PromptTemplate(Runnable[dict, StringPromptValue]):
    """Real LangChain's `PromptTemplate`, trimmed to its most-used
    construction path (`from_template`) and its `Runnable` entry point
    (`invoke`), which is what lets a `PromptTemplate` sit directly in an
    LCEL pipe (`... | prompt | llm`)."""

    def __init__(self, template: str, input_variables: list[str]) -> None:
        self.template = template
        self.input_variables = input_variables

    @classmethod
    def from_template(cls, template: str) -> PromptTemplate:
        formatter = string.Formatter()
        variables = sorted(
            {field_name for _, field_name, _, _ in formatter.parse(template) if field_name}
        )
        return cls(template, variables)

    def format(self, **kwargs: str) -> str:
        missing = [v for v in self.input_variables if v not in kwargs]
        if missing:
            raise PromptInputError(
                f"Missing required prompt variable(s): {missing} "
                f"(template needs {self.input_variables})"
            )
        return self.template.format(**kwargs)

    def invoke(self, input: dict) -> StringPromptValue:  # noqa: A002
        if not isinstance(input, dict):
            raise TypeError(
                f"PromptTemplate.invoke() needs a dict of {self.input_variables}, "
                f"got {type(input).__name__}"
            )
        return StringPromptValue(self.format(**input))

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"PromptTemplate(input_variables={self.input_variables!r})"


__all__ = ["PromptInputError", "PromptTemplate", "StringPromptValue"]
