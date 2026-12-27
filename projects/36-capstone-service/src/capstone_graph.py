"""Milestones 47-48 -- the capstone's own top-level graph.

Milestone 47 built the skeleton, per the Milestone 46 design doc's build
plan: "`capstone_graph.py`'s `security_gate -> route -> act ->
audit_output` graph stubbed with a no-op `act` node ... this milestone's
tests prove the skeleton's control flow (security gate blocks/passes
correctly, routing picks the right branch for 3 synthetic intents) before
any real tool is plugged in, the same 'prove the frame before the content'
order Milestone 33 used for the original LangGraph shim."

    START -> security_gate -> (conditional) -> blocked_render -> END
                            -> (conditional) -> route -> act -> audit_output -> END

This is deliberately the *same shape* Milestone 45's `capstone_graph.py`
already proved for `security_gate`/`blocked_render`/`audit_output` (that
module is read directly by this project's author as the reference
implementation) -- reused here, not reinvented, with one new seam in the
middle: Milestone 45's single `converse` node (which called straight into
a `ConversationalAgent`) is replaced by this project's own `route -> act`
pair, because Milestones 48-50 need an explicit routing decision to exist
*before* any real tool gets wired behind it.

Milestone 48 ("Wire in the RAG pipeline as the `route="research_question"`
branch's tool, reusing `RegistryDrivenRagTool` from Milestone 45
byte-for-byte") replaces the `research_question` branch's stub reply with
a real call into that tool: `act_node` now builds one
`RegistryDrivenRagTool` per `CapstoneGraphDeps` (same "expensive setup
paid once per session, cheap per-turn graph" split the tool's own
docstring documents) and, for a `research_question` route, calls it with
the (possibly redacted) effective message as the question. The `calculate`
and `diagnosis_request` branches are still deliberate `"[stub]"` no-ops --
Milestones 49 and 50 wire those in next -- so `act_node`'s body is now a
genuine per-route dispatch rather than one flat stub-reply lookup.
`audit_output_node` is updated to carry the RAG tool's real `sources`/
`supporting_sentences` into its own defense-in-depth scan (instead of the
always-empty lists Milestone 47 used, since no real answer existed yet),
so a second, independent injection scan is genuinely exercised against
real retrieved-document content flowing through the new top-level graph --
not just inside the tool itself.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypedDict

from capstone_access import (
    END,
    START,
    ModelVersionRegistry,
    OutputScanResult,
    RegistryDrivenRagTool,
    RiskLevel,
    StateGraph,
    Tracer,
    build_default_registry,
    redact_matches,
    scan_rag_answer,
    scan_text,
)
from routing import ALL_ROUTES, CHITCHAT_ROUTE, RESEARCH_ROUTE, classify_route

BLOCKED_REPLY = (
    "I can't act on that message -- it matched a high-confidence "
    "prompt-injection signature before it ever reached my router or "
    "tools. If this was a genuine question, please rephrase it without "
    "instruction-override or role-manipulation language."
)

# The `act` node's stub reply for routes that still have no real tool
# wired in -- deliberately labeled "[stub]" so no test or demo script can
# mistake this output for a real tool result. `research_question` is no
# longer in this dict as of Milestone 48 (it now calls a real
# `RegistryDrivenRagTool`); `diagnosis_request` and the calculator are
# still stubs until Milestones 49/50. `chitchat` has no tool to wire in
# and keeps a reply shaped like this indefinitely.
_STUB_REPLIES = {
    "calculate": "[stub] would call the calculator tool next (not wired in until a future milestone).",
    "diagnosis_request": "[stub] would call the new diagnosis tool next (Milestone 50 wires this in for real).",
    CHITCHAT_ROUTE: "Hi! I'm the capstone assistant's control-flow skeleton -- "
    "my real tools aren't all wired in yet (see Milestones 49-50), but I can "
    "already tell you I wouldn't have called one for that message.",
}

# Prefixed onto a RAG answer that failed (empty/not-grounded) rather than
# raising, so a bad retrieval never crashes the turn -- same
# never-let-a-pipeline-internal-error-escape posture
# `RegistryDrivenRagTool.call` itself already documents.
_RAG_UNAVAILABLE_REPLY = (
    "I couldn't find a grounded answer to that in the research corpus "
    "right now ({reason}). Try rephrasing, or ask something closer to "
    "the indexed documents."
)


class CapstoneState(TypedDict, total=False):
    user_message: str
    effective_message: str
    input_scan: dict[str, Any]
    blocked: bool
    block_reason: str | None
    route: str | None
    final_reply: str
    # Populated only on the research_question route (Milestone 48), so
    # `audit_output_node` can scan the real sources/supporting sentences
    # instead of always-empty placeholders.
    rag_sources: list[str]
    rag_supporting_sentences: list[str]
    output_scan: dict[str, Any]


@dataclass
class CapstoneGraphDeps:
    """Everything a compiled Milestone 47/48 graph's nodes close over.
    Built once per service/session and shared across every turn that
    session's graph processes -- same "shared, expensive-to-build
    dependencies, cheap-to-rebuild graph" split Milestone 45's own
    `CapstoneGraphDeps` uses. As of Milestone 48, `rag_tool` is this
    project's first real per-session dependency of that shape (the
    "build once, reuse across turns" pipeline cold-start every RAG tool in
    this repo follows) -- the `conversational_agent`-style field Milestone
    45 has, but for this project's own RAG tool instead."""

    tracer: Tracer
    # Milestone 48: a real `RegistryDrivenRagTool`, built once (expensive:
    # it cold-starts a full `RagPipeline` -- chunk, embed, index the
    # Milestone 16 corpus) and reused for every research_question turn
    # this graph instance processes. Defaults to the active registry
    # version via `build_default_rag_tool()` below; a test or caller can
    # still override it (e.g. to pin a specific answer_generator version)
    # by constructing `CapstoneGraphDeps` directly.
    rag_tool: RegistryDrivenRagTool = field(default_factory=lambda: build_default_rag_tool())
    # Records every route this graph instance has chosen, in order --
    # purely for this milestone's own integration tests to assert the
    # skeleton's control flow end-to-end without reaching into the
    # tracer's internals. Milestones 49-50 are expected to drop this once
    # real per-route tool calls make it redundant.
    routed: list[str] = field(default_factory=list)


def build_default_rag_tool() -> RegistryDrivenRagTool:
    """Builds a `RegistryDrivenRagTool` against the active registered
    `answer_generator` version, from a fresh `ModelVersionRegistry` --
    mirroring the default `CapstoneGraphDeps.rag_tool` construction
    Milestone 45's own graph-builder scripts use for their own default
    dependency wiring."""
    registry: ModelVersionRegistry = build_default_registry()
    return RegistryDrivenRagTool(registry)


def security_gate_node(deps: CapstoneGraphDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        message = state["user_message"]
        with deps.tracer.step(
            "security_gate", "scan raw user message for direct prompt injection", {"message": message}
        ) as step:
            scan = scan_text(message)
            step.outputs = {"risk_level": scan.risk_level.value, "risk_score": scan.risk_score}

            if scan.risk_level is RiskLevel.MALICIOUS:
                return {
                    "input_scan": scan.to_dict(),
                    "blocked": True,
                    "block_reason": (
                        f"direct prompt-injection signature(s) matched: "
                        f"{sorted(c.value for c in scan.categories)}"
                    ),
                    "effective_message": message,
                }

            effective = redact_matches(message, scan) if scan.is_flagged else message
            return {
                "input_scan": scan.to_dict(),
                "blocked": False,
                "block_reason": None,
                "effective_message": effective,
            }

    return _node


def _route_after_security_gate(state: dict[str, Any]) -> str:
    return "blocked" if state.get("blocked") else "clean"


def blocked_render_node(deps: CapstoneGraphDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        with deps.tracer.step("blocked_render", "render the blocked-message reply", {}):
            pass
        return {"final_reply": BLOCKED_REPLY, "route": None}

    return _node


def route_node(deps: CapstoneGraphDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        message = state["effective_message"]
        with deps.tracer.step("route", "decide which of 3 tool branches (or chitchat) this message needs", {"message": message}) as step:
            chosen = classify_route(message)
            if chosen not in ALL_ROUTES:  # pragma: no cover - defensive, classify_route's own contract
                raise ValueError(f"classify_route returned an unknown route: {chosen!r}")
            step.outputs = {"route": chosen}
        deps.routed.append(chosen)
        return {"route": chosen}

    return _node


def _act_research_question(deps: CapstoneGraphDeps, message: str, step) -> dict[str, Any]:
    """Milestone 48: the research_question branch's real tool call. Reuses
    `RegistryDrivenRagTool.call` unchanged -- it already validates
    arguments, builds a real grounded `answer`/`sources`/
    `supporting_sentences` payload, and scans/sanitizes that payload for
    indirect prompt injection before returning it (Milestone 43's
    defense), all via the one `spec.name` ("query_knowledge_base")
    argument contract the tool shares with Milestone 20's `RagQueryTool`.
    """
    result = deps.rag_tool.call({"question": message})
    if not result.ok:
        step.outputs = {"ok": False, "error": result.error}
        return {
            "final_reply": _RAG_UNAVAILABLE_REPLY.format(reason=result.error),
            "rag_sources": [],
            "rag_supporting_sentences": [],
        }

    output = result.output
    sources = output.get("sources") or []
    supporting = output.get("supporting_sentences") or []
    answer = output.get("answer", "")
    if sources:
        reply = f"{answer}\n\nSources: {', '.join(sources)}"
    else:
        reply = answer
    step.outputs = {
        "ok": True,
        "grounded": output.get("grounded"),
        "n_sources": len(sources),
        "answer_generator_version": output.get("answer_generator_version"),
    }
    return {
        "final_reply": reply,
        "rag_sources": sources,
        "rag_supporting_sentences": supporting,
    }


def act_node(deps: CapstoneGraphDeps):
    """Per-route dispatch. `research_question` calls the real Milestone 48
    `RegistryDrivenRagTool`; `calculate` and `diagnosis_request` are still
    deliberate `"[stub]"` no-ops (Milestones 49-50 wire those in next);
    `chitchat` has a fixed reply. This node's *name* and position in the
    graph do not change as each route's stub is replaced in turn."""

    def _node(state: dict[str, Any]) -> dict[str, Any]:
        route = state.get("route", CHITCHAT_ROUTE)
        with deps.tracer.step("act", "per-route dispatch -- real tool calls wired in route by route", {"route": route}) as step:
            if route == RESEARCH_ROUTE:
                result = _act_research_question(deps, state["effective_message"], step)
            else:
                reply = _STUB_REPLIES[route]
                step.outputs = {"reply_length": len(reply)}
                result = {"final_reply": reply}
        return result

    return _node


def audit_output_node(deps: CapstoneGraphDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        reply = state.get("final_reply", "")
        with deps.tracer.step("audit_output", "defense-in-depth scan of the final reply text", {}) as step:
            # Milestone 48: for a research_question turn, scan the *real*
            # sources/supporting sentences the RAG tool returned (carried
            # in state by `_act_research_question`) instead of the
            # always-empty placeholders Milestone 47 used, since no real
            # answer existed yet at that point. Every other route still
            # has no per-source list, so those two still default to empty.
            scan: OutputScanResult = scan_rag_answer(
                {
                    "answer": reply,
                    "sources": state.get("rag_sources", []),
                    "supporting_sentences": state.get("rag_supporting_sentences", []),
                }
            )
            step.outputs = {"risk_level": scan.worst_level.value if scan.is_flagged else "clean"}
        return {"output_scan": scan.to_dict()}

    return _node


def build_capstone_graph(deps: CapstoneGraphDeps):
    """Builds and compiles the Milestone 47 top-level graph described in
    this module's docstring."""
    graph: StateGraph = StateGraph(CapstoneState)
    graph.add_node("security_gate", security_gate_node(deps))
    graph.add_node("blocked_render", blocked_render_node(deps))
    graph.add_node("route", route_node(deps))
    graph.add_node("act", act_node(deps))
    graph.add_node("audit_output", audit_output_node(deps))

    graph.add_edge(START, "security_gate")
    graph.add_conditional_edges(
        "security_gate",
        _route_after_security_gate,
        {"blocked": "blocked_render", "clean": "route"},
    )
    graph.add_edge("blocked_render", END)
    graph.add_edge("route", "act")
    graph.add_edge("act", "audit_output")
    graph.add_edge("audit_output", END)

    return graph.compile()


def run_capstone_turn(compiled_graph, user_message: str) -> dict[str, Any]:
    """Convenience wrapper mirroring Milestone 45's own `run_capstone_turn`
    call shape."""
    return compiled_graph.invoke({"user_message": user_message})
