"""Milestone 47 -- the capstone's own top-level graph, per the Milestone 46
design doc's build plan: "`capstone_graph.py`'s `security_gate -> route ->
act -> audit_output` graph stubbed with a no-op `act` node ... this
milestone's tests prove the skeleton's control flow (security gate
blocks/passes correctly, routing picks the right branch for 3 synthetic
intents) before any real tool is plugged in, the same 'prove the frame
before the content' order Milestone 33 used for the original LangGraph
shim."

    START -> security_gate -> (conditional) -> blocked_render -> END
                            -> (conditional) -> route -> act -> audit_output -> END

This is deliberately the *same shape* Milestone 45's `capstone_graph.py`
already proved for `security_gate`/`blocked_render`/`audit_output` (that
module is read directly by this project's author as the reference
implementation) -- reused here, not reinvented, with one new seam in the
middle: Milestone 45's single `converse` node (which called straight into
a `ConversationalAgent`) is replaced by this project's own `route -> act`
pair, because Milestones 48-50 need an explicit routing decision to exist
*before* any real tool gets wired behind it. `act` is a deliberate no-op in
this milestone: it only records which route was chosen and returns a
clearly-labeled stub reply, so `audit_output`'s input-shape contract (a
`final_reply` string) is proven end-to-end even though no node downstream
of `route` does real work yet.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypedDict

from capstone_access import (
    END,
    START,
    OutputScanResult,
    RiskLevel,
    StateGraph,
    Tracer,
    redact_matches,
    scan_rag_answer,
    scan_text,
)
from routing import ALL_ROUTES, CHITCHAT_ROUTE, classify_route

BLOCKED_REPLY = (
    "I can't act on that message -- it matched a high-confidence "
    "prompt-injection signature before it ever reached my router or "
    "tools. If this was a genuine question, please rephrase it without "
    "instruction-override or role-manipulation language."
)

# The no-op `act` node's stub reply, one per route -- deliberately labeled
# "[stub]" so no test or demo script can mistake this milestone's output for
# a real tool result. Milestones 48 (research_question), 50 (diagnosis_
# request) and the existing calculator (reused unchanged once wired in)
# replace these one at a time; `chitchat` has no tool to wire in and keeps
# a reply shaped like this indefinitely.
_STUB_REPLIES = {
    "calculate": "[stub] would call the calculator tool next (not wired in until routing is reused by Milestone 48+).",
    "diagnosis_request": "[stub] would call the new diagnosis tool next (Milestone 50 wires this in for real).",
    "research_question": "[stub] would call the RAG tool next (Milestone 48 wires this in for real).",
    CHITCHAT_ROUTE: "Hi! I'm the capstone assistant's control-flow skeleton -- "
    "my real tools aren't wired in yet (see Milestones 48-50), but I can "
    "already tell you I wouldn't have called one for that message.",
}


class CapstoneState(TypedDict, total=False):
    user_message: str
    effective_message: str
    input_scan: dict[str, Any]
    blocked: bool
    block_reason: str | None
    route: str | None
    final_reply: str
    output_scan: dict[str, Any]


@dataclass
class CapstoneGraphDeps:
    """Everything a compiled Milestone 47 graph's nodes close over. Built
    once per service/session and shared across every turn that session's
    graph processes -- same "shared, expensive-to-build dependencies,
    cheap-to-rebuild graph" split Milestone 45's own `CapstoneGraphDeps`
    uses, minus the `conversational_agent` field (no agent is wired in
    yet -- see `act_node`)."""

    tracer: Tracer
    # Records every route this graph instance has chosen, in order --
    # purely for this milestone's own integration tests to assert the
    # skeleton's control flow end-to-end without reaching into the
    # tracer's internals. Milestones 48-50 are expected to drop this once
    # real per-route tool calls make it redundant.
    routed: list[str] = field(default_factory=list)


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


def act_node(deps: CapstoneGraphDeps):
    """Deliberate no-op, per this milestone's scope: records which route
    was chosen and returns a clearly-labeled stub reply. Milestones 48-50
    replace this node's body one route at a time with a real tool call;
    its node *name* and position in the graph do not change."""

    def _node(state: dict[str, Any]) -> dict[str, Any]:
        route = state.get("route", CHITCHAT_ROUTE)
        with deps.tracer.step("act", "no-op stub -- real tool wiring starts at Milestone 48", {"route": route}) as step:
            reply = _STUB_REPLIES[route]
            step.outputs = {"reply_length": len(reply)}
        return {"final_reply": reply}

    return _node


def audit_output_node(deps: CapstoneGraphDeps):
    def _node(state: dict[str, Any]) -> dict[str, Any]:
        reply = state.get("final_reply", "")
        with deps.tracer.step("audit_output", "defense-in-depth scan of the final reply text", {}) as step:
            # Same documented simplification Milestone 45's own
            # `audit_output_node` makes: no per-source list exists at this
            # layer yet (no RAG tool is wired in until Milestone 48), so
            # `sources`/`supporting_sentences` are left empty.
            scan: OutputScanResult = scan_rag_answer(
                {"answer": reply, "sources": [], "supporting_sentences": []}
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
