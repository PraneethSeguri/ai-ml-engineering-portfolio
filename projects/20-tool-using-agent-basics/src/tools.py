"""Milestone 31: the agent's one real, callable tool.

A "tool" here means exactly what real tool-calling LLM APIs (OpenAI's
`tools=[...]`, Anthropic's `tools=[...]`) mean by it: a name, a natural-
language description (what an LLM would read to decide *whether* to call
it), and a JSON-Schema-shaped parameter contract (what an LLM would read to
decide *how* to call it) -- plus, here, a real `call()` that actually does
the work. This module defines that contract once (`ToolSpec`) and one real
implementation of it (`RagQueryTool`), rather than hand-waving the schema
and jumping straight to "call the function."

`RagQueryTool` wraps the real, unmodified Milestone 25 Flask API
(`projects/14-rag-api-service/src/app.py`'s `create_app()`) via Flask's own
real `test_client()` -- a genuine in-process HTTP call through the real
WSGI app (request parsing, Pydantic validation, rate limiting, structured
logging, and the real Milestone 19 `RagPipeline` all actually run), not a
mock and not a direct Python call into the pipeline underneath it. That
matters for this milestone specifically: "tool-using agent" architectures
in production treat tools as black-box APIs with their own validation and
failure modes (4xx/5xx, rate limits), and this project's error-handling
tests (see `tests/test_tools.py` and Milestone 34's planned agent-error-
recovery follow-up) depend on the tool genuinely being able to fail that
way, not just raise a Python exception a mock chose to raise.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from agent_access import create_app


class ToolArgumentError(ValueError):
    """Raised when arguments passed to a tool fail its own parameter schema."""


class ToolExecutionError(RuntimeError):
    """Raised when a tool's underlying call fails (non-2xx response, etc.)."""


@dataclass(frozen=True)
class ToolParameter:
    """One parameter in a tool's JSON-Schema-shaped parameter contract."""

    name: str
    type: str  # "string" | "integer" | "number" | "boolean"
    required: bool
    description: str = ""
    minimum: float | None = None
    maximum: float | None = None

    def validate(self, value: Any) -> Any:
        """Validate and coerce a single raw value against this parameter's
        type/range contract. Raises `ToolArgumentError` on any violation --
        collecting-all-violations (Milestone 22's `schema.py` style) isn't
        needed here since the agent re-asks per-parameter in its own loop.
        """
        type_map: dict[str, tuple[type, ...]] = {
            "string": (str,),
            "integer": (int,),
            "number": (int, float),
            "boolean": (bool,),
        }
        expected_types = type_map[self.type]
        # bool is an int subclass in Python -- the same real gotcha Milestone
        # 22's `schema.py` guards against for a numeric field must be guarded
        # here too, in the opposite direction: a bare `bool` must never be
        # silently accepted as a valid "integer"/"number" argument.
        if self.type in ("integer", "number") and isinstance(value, bool):
            raise ToolArgumentError(
                f"parameter '{self.name}' must be a {self.type}, got bool"
            )
        if not isinstance(value, expected_types):
            raise ToolArgumentError(
                f"parameter '{self.name}' must be a {self.type}, "
                f"got {type(value).__name__}"
            )
        if self.type == "string" and not value.strip():
            raise ToolArgumentError(f"parameter '{self.name}' must not be blank")
        if self.minimum is not None and value < self.minimum:
            raise ToolArgumentError(
                f"parameter '{self.name}' must be >= {self.minimum}, got {value}"
            )
        if self.maximum is not None and value > self.maximum:
            raise ToolArgumentError(
                f"parameter '{self.name}' must be <= {self.maximum}, got {value}"
            )
        return value


@dataclass(frozen=True)
class ToolResult:
    """The outcome of one real tool call."""

    tool_name: str
    arguments: dict[str, Any]
    ok: bool
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "ok": self.ok,
            "output": self.output,
            "error": self.error,
        }


@dataclass(frozen=True)
class ToolSpec:
    """The LLM-facing contract for a tool: name, description, parameters.

    `to_schema()` renders this the way a real tool-calling API expects a
    tool to be declared (an OpenAI/Anthropic-shaped JSON tool spec) -- this
    project's `function_calling.py` reads `parameters` from this schema to
    know which arguments it must extract from a user's message, so the
    schema is the actual source of truth, not just documentation.
    """

    name: str
    description: str
    parameters: tuple[ToolParameter, ...]

    def to_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": {
                    p.name: {
                        "type": p.type,
                        "description": p.description,
                        **({"minimum": p.minimum} if p.minimum is not None else {}),
                        **({"maximum": p.maximum} if p.maximum is not None else {}),
                    }
                    for p in self.parameters
                },
                "required": [p.name for p in self.parameters if p.required],
            },
        }

    def validate_arguments(self, arguments: dict[str, Any]) -> dict[str, Any]:
        by_name = {p.name: p for p in self.parameters}
        unknown = set(arguments) - set(by_name)
        if unknown:
            raise ToolArgumentError(
                f"unknown argument(s) for tool '{self.name}': {sorted(unknown)}"
            )
        missing = [p.name for p in self.parameters if p.required and p.name not in arguments]
        if missing:
            raise ToolArgumentError(
                f"missing required argument(s) for tool '{self.name}': {missing}"
            )
        validated: dict[str, Any] = {}
        for p in self.parameters:
            if p.name in arguments:
                validated[p.name] = p.validate(arguments[p.name])
        return validated


class RagQueryTool:
    """Wraps the real Milestone 25 RAG API's `POST /query` as one tool.

    One Flask `test_client()` and one `create_app()` call are built and
    reused for the lifetime of this object (not re-created per call), the
    same "build once, call many times" discipline Milestone 19's
    `RagPipeline.build_default()` and Milestone 25's own app factory already
    establish -- re-building the whole RAG pipeline on every tool call would
    be real, measurable, avoidable overhead.
    """

    spec = ToolSpec(
        name="query_knowledge_base",
        description=(
            "Answers a question using the indexed machine-learning knowledge "
            "base (the same 5-document corpus Milestones 16-30 built, index, "
            "and evaluate). Use this tool whenever the user asks a factual "
            "question about machine learning concepts such as RAG, "
            "embeddings, overfitting, vector databases, or related topics. "
            "Returns a grounded answer plus the source document(s) it was "
            "drawn from."
        ),
        parameters=(
            ToolParameter(
                name="question",
                type="string",
                required=True,
                description="The user's question, verbatim.",
            ),
            ToolParameter(
                name="n_results",
                type="integer",
                required=False,
                description="How many source chunks to retrieve (1-10).",
                minimum=1,
                maximum=10,
            ),
        ),
    )

    def __init__(self) -> None:
        self._app = create_app()
        self._client = self._app.test_client()

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            validated = self.spec.validate_arguments(arguments)
        except ToolArgumentError as exc:
            return ToolResult(
                tool_name=self.spec.name, arguments=arguments, ok=False, error=str(exc)
            )

        body: dict[str, Any] = {"question": validated["question"]}
        if "n_results" in validated:
            body["n_results"] = validated["n_results"]

        response = self._client.post(
            "/query", data=json.dumps(body), content_type="application/json"
        )
        payload = response.get_json(silent=True) or {}

        if response.status_code != 200:
            return ToolResult(
                tool_name=self.spec.name,
                arguments=validated,
                ok=False,
                error=(
                    f"RAG API returned HTTP {response.status_code}: "
                    f"{payload.get('error', payload)}"
                ),
            )

        return ToolResult(
            tool_name=self.spec.name, arguments=validated, ok=True, output=payload
        )

    def health_check(self) -> bool:
        response = self._client.get("/health")
        return response.status_code == 200
