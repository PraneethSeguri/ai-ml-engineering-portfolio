"""Milestone 45 -- Phase 3 capstone: `CapstoneAgent`, the one object that
wires every reused layer (Milestones 31-44) plus this project's three new
adapters (`SecurityGuardedTool`, `RegistryDrivenRagTool`,
`RegistryPlanningAgent`) into the new top-level graph from
`capstone_graph.py`, and exposes one `handle_turn(message)` call per HTTP
request (`capstone_api.py`).

Composition order, bottom to top (each layer reused completely unchanged
except where noted):

    CalculatorTool (M21/32)         RegistryDrivenRagTool (NEW, M39-driven)
          |                                    |
    SecurityGuardedTool (NEW, wraps M43's SanitizingTool, ToolResult-safe)
          |
    TracedTool (M38) -- same shared Tracer for every tool
          |
    {"calculate": ..., "query_knowledge_base": ...}  tools dict
          |
    RegistryPlanningAgent (NEW, M36 + M39-driven decomposer)
          |
    ConversationalAgent (M37) -- "that"/"it" memory
          |
    CapstoneGraphDeps -> build_capstone_graph() (NEW top-level graph, M33-style)
          |
    CapstoneAgent.handle_turn(message)

**Shared raw tools, per-session wrapping -- same split Milestone 40's
`traced_conversational_agent.py` documents for its own tools.**
`RegistryDrivenRagTool` builds a real `RagPipeline` in its constructor
(vector index, fitted embedder -- the same real, expensive cold start
Milestone 20's `RagQueryTool` pays once per process). A multi-session HTTP
service cannot afford to re-pay that per session, so `build_default_raw_tools()`
builds the *raw* `{"calculate": CalculatorTool(), "query_knowledge_base":
RegistryDrivenRagTool(...)}` dict once per process (`capstone_api.py`'s
`create_app()` time), and `CapstoneAgent.__init__` wraps those shared raw
tools in a fresh `SecurityGuardedTool` + `TracedTool` pair *per session* --
cheap, stateful-only-in-the-lightweight-sense objects (an audit log, a
tracer) that must not be shared across sessions. Everything else inside a
`CapstoneAgent` (the conversation memory, the tracer, the compiled graph)
is scoped to that one session, mirroring Milestone 40's session model
exactly.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from capstone_access import (
    DEFAULT_MAX_RETRIES,
    CalculatorTool,
    ConversationalAgent,
    ModelVersionRegistry,
    TracedTool,
    Tracer,
    build_default_registry,
)
from capstone_graph import CapstoneGraphDeps, build_capstone_graph
from capstone_planning_agent import build_registry_planning_agent
from registry_rag_tool import build_registry_driven_rag_tool
from security_guarded_tool import SecurityGuardedTool

CALCULATE_TOOL_NAME = "calculate"
RAG_TOOL_NAME = "query_knowledge_base"


@dataclass(frozen=True)
class CapstoneTurnResult:
    """One `handle_turn()` call's full outcome -- the agent's reply plus
    every layer's audit/trace evidence for that one turn, the shape a
    caller (a test, the Flask API) needs to verify every layer actually
    ran, not just that *a* reply came back."""

    final_reply: str
    blocked: bool
    block_reason: str | None
    tool_name: str | None
    numeric_result: float | None
    input_scan: dict[str, Any]
    output_scan: dict[str, Any]
    trace_events: list[dict[str, Any]]
    security_audit: list[dict[str, Any]]
    answer_generator_version: str
    decomposer_version: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "final_reply": self.final_reply,
            "blocked": self.blocked,
            "block_reason": self.block_reason,
            "tool_name": self.tool_name,
            "numeric_result": self.numeric_result,
            "input_scan": self.input_scan,
            "output_scan": self.output_scan,
            "trace": self.trace_events,
            "security_audit": self.security_audit,
            "answer_generator_version": self.answer_generator_version,
            "decomposer_version": self.decomposer_version,
        }


def build_default_raw_tools(
    registry: ModelVersionRegistry,
    *,
    answer_generator_version: str | None = None,
    rag_db_path: str = ":memory:",
) -> dict[str, Any]:
    """Builds the real, shared, process-wide *raw* tools -- no security or
    tracing wrapping yet, see module docstring. Call this once per process
    (or once per distinct `answer_generator_version` an app wants to
    serve), never per session or per request."""
    return {
        CALCULATE_TOOL_NAME: CalculatorTool(),
        RAG_TOOL_NAME: build_registry_driven_rag_tool(
            registry, answer_generator_version=answer_generator_version, db_path=rag_db_path
        ),
    }


def _wrap_tools_for_session(raw_tools: dict[str, Any], tracer: Tracer) -> dict[str, Any]:
    """Wraps each shared raw tool in a fresh `SecurityGuardedTool` (its own
    audit log) + `TracedTool` (the session's own tracer) pair -- cheap,
    does no I/O or indexing work, safe to do once per session."""
    return {name: TracedTool(SecurityGuardedTool(tool), tracer) for name, tool in raw_tools.items()}


class CapstoneAgent:
    """One session's worth of the Milestone 45 capstone agent: its own
    security-wrapped/traced tools (built from *shared* raw tools, see
    module docstring), memory, tracer, and compiled graph."""

    def __init__(
        self,
        *,
        registry: ModelVersionRegistry | None = None,
        raw_tools: dict[str, Any] | None = None,
        answer_generator_version: str | None = None,
        decomposer_version: str | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
        rag_db_path: str = ":memory:",
    ) -> None:
        self.registry = registry if registry is not None else build_default_registry()
        self.tracer = Tracer()
        raw_tools = (
            raw_tools
            if raw_tools is not None
            else build_default_raw_tools(
                self.registry,
                answer_generator_version=answer_generator_version,
                rag_db_path=rag_db_path,
            )
        )
        self.tools = _wrap_tools_for_session(raw_tools, self.tracer)

        planning_agent = build_registry_planning_agent(
            self.registry, self.tools, decomposer_version=decomposer_version, max_retries=max_retries
        )
        self._conversational_agent = ConversationalAgent(planning_agent=planning_agent)
        self._decomposer_version = planning_agent.resolved_decomposer_version

        # The RAG tool's resolved version lives inside the (possibly
        # security/traced-wrapped) tool chain -- unwrap it once here so
        # `handle_turn()` never has to know how many layers deep it is.
        rag_tool = _unwrap_rag_tool(self.tools[RAG_TOOL_NAME])
        self._answer_generator_version = rag_tool.resolved_version if rag_tool is not None else "unknown"

        deps = CapstoneGraphDeps(conversational_agent=self._conversational_agent, tracer=self.tracer)
        self._graph = build_capstone_graph(deps)

    @property
    def memory(self):
        return self._conversational_agent.memory

    def reset(self) -> None:
        self._conversational_agent.reset()

    def _security_audit_snapshot(self) -> list[dict[str, Any]]:
        audit: list[dict[str, Any]] = []
        for name, tool in self.tools.items():
            guarded = _unwrap_security_guarded_tool(tool)
            if guarded is not None and guarded.audit_log:
                last = guarded.audit_log[-1]
                audit.append({"tool_name": name, **last.to_dict()})
        return audit

    def handle_turn(self, message: str) -> CapstoneTurnResult:
        start_seq = len(self.tracer.events)
        state = self._graph.invoke({"user_message": message})
        trace_events = [e.to_dict() for e in self.tracer.events[start_seq:]]

        return CapstoneTurnResult(
            final_reply=state.get("final_reply", ""),
            blocked=bool(state.get("blocked", False)),
            block_reason=state.get("block_reason"),
            tool_name=state.get("tool_name"),
            numeric_result=state.get("numeric_result"),
            input_scan=state.get("input_scan", {}),
            output_scan=state.get("output_scan", {}),
            trace_events=trace_events,
            security_audit=self._security_audit_snapshot(),
            answer_generator_version=self._answer_generator_version,
            decomposer_version=self._decomposer_version,
        )


def _unwrap_security_guarded_tool(tool: Any) -> SecurityGuardedTool | None:
    """Tools are wrapped `TracedTool(SecurityGuardedTool(inner))` by
    `_build_default_tools` -- this walks `.wrapped`/`._inner`-style seams
    to find the `SecurityGuardedTool` layer, however deep it's nested, so
    callers never hardcode the exact wrapping depth."""
    seen = tool
    for _ in range(5):
        if isinstance(seen, SecurityGuardedTool):
            return seen
        inner = getattr(seen, "wrapped", None)
        if inner is None:
            return None
        seen = inner
    return None


def _unwrap_rag_tool(tool: Any):
    """Walks `TracedTool.wrapped` -> `SecurityGuardedTool._sanitizing._inner`
    (the exact two wrapping layers `_build_default_tools` applies) to find
    the innermost tool object, then returns it if it exposes
    `resolved_version` (i.e. is a `RegistryDrivenRagTool`)."""
    seen = tool
    for _ in range(5):
        if hasattr(seen, "resolved_version"):
            return seen
        if isinstance(seen, SecurityGuardedTool):
            seen = seen._sanitizing._inner
            continue
        inner = getattr(seen, "wrapped", None)
        if inner is None:
            return None
        seen = inner
    return None


def build_default_capstone_agent(
    *,
    registry: ModelVersionRegistry | None = None,
    raw_tools: dict[str, Any] | None = None,
    answer_generator_version: str | None = None,
    decomposer_version: str | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    rag_db_path: str = ":memory:",
) -> CapstoneAgent:
    """Factory mirroring every other `build_default_*` helper in this
    repo."""
    return CapstoneAgent(
        registry=registry,
        raw_tools=raw_tools,
        answer_generator_version=answer_generator_version,
        decomposer_version=decomposer_version,
        max_retries=max_retries,
        rag_db_path=rag_db_path,
    )
