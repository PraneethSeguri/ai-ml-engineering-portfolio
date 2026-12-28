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

Milestone 49 ("Wire in the agent/planning layer -- `RegistryPlanningAgent`
+ `ConversationalAgent` memory + `Tracer`, all reused unchanged from
Milestone 45, now sitting *inside* the new `act` node so multi-step
requests ... get decomposed and routed per sub-task") adds the second
real tool-composition path `act_node` can take: when the effective message
actually decomposes into more than one sub-task (Milestone 36's
`decompose_into_subtasks`, used here only as a cheap pre-check -- the
agent/planning layer still does its own, authoritative, registry-resolved
decomposition once it is actually invoked), `act_node` hands the *whole*
turn to a lazily-built `ConversationalAgent` wrapping Milestone 45's
`RegistryPlanningAgent`, composed here (not reused as an object, since no
prior milestone built one over *this* project's own `rag_tool` + a fresh
`CalculatorTool`) over this project's two real tools: the Milestone 48
`rag_tool` (shared, not rebuilt) and a brand-new `CalculatorTool` (the
second real tool this project gets, now that the agent/planning layer that
knows how to route to it exists). A single-intent message -- the common
case, and everything Milestone 47/48's own tests already cover -- still
takes the direct, single-tool-call path unchanged, so no existing passing
test's asserted behavior or exact reply text changes. `diagnosis_request`
is still a deliberate `"[stub]"` -- Milestone 50 wires in the new
classifier tool next -- and `chitchat` still has no tool to route to.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypedDict

from capstone_access import (
    END,
    START,
    CalculatorTool,
    ConversationalAgent,
    DiagnosisTool,
    ModelVersionRegistry,
    MultiToolPlanner,
    OutputScanResult,
    RegistryDrivenRagTool,
    RegistryPlanningAgent,
    RiskLevel,
    StateGraph,
    Tracer,
    build_default_registry,
    build_registry_planning_agent,
    decompose_into_subtasks,
    extract_feature_payload,
    redact_matches,
    scan_rag_answer,
    scan_text,
)
from routing import (
    ALL_ROUTES,
    CALCULATE_ROUTE,
    CHITCHAT_ROUTE,
    DIAGNOSIS_ROUTE,
    RESEARCH_ROUTE,
    classify_route,
)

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
# `RegistryDrivenRagTool`), and `calculate` is no longer in it as of
# Milestone 49 (it now calls a real `CalculatorTool` via the new agent/
# planning layer -- see `_act_single_tool_route`/`_act_multi_step` below).
# `diagnosis_request` is no longer in this dict as of Milestone 50 (it now
# calls a real `DiagnosisTool`). `chitchat` has no tool to wire in and
# keeps a reply shaped like this indefinitely.
_STUB_REPLIES = {
    CHITCHAT_ROUTE: "Hi! I'm the capstone assistant's control-flow skeleton -- "
    "I wouldn't have called a tool for that message.",
}

# Prefixed onto a diagnosis answer that failed (missing/invalid features,
# or the underlying service unavailable) rather than raising, the same
# never-crash-the-turn posture `_RAG_UNAVAILABLE_REPLY` already documents
# for the research_question branch.
_DIAGNOSIS_UNAVAILABLE_REPLY = (
    "I couldn't produce a diagnosis for that message ({reason})."
)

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
    # Milestone 49: the agent/planning layer -- a `ConversationalAgent`
    # wrapping a `RegistryPlanningAgent` over this session's own `rag_tool`
    # plus a fresh `CalculatorTool`. Deliberately **not** a dataclass
    # `default_factory` field: building it eagerly would require every
    # `rag_tool` this project is ever constructed with (including test
    # doubles with no real `.spec`, e.g.
    # `tests/test_research_question_rag_wiring.py`'s `_FailingRagTool`) to
    # satisfy `MultiToolPlanner`'s real tool-spec contract, even for a test
    # that only exercises the single-tool-call path and never needs the
    # agent/planning layer at all. `ensure_conversational_agent()` below
    # builds and caches it lazily, on first real use, exactly once per
    # `CapstoneGraphDeps` instance -- still overridable by a caller/test
    # that wants to pass its own (e.g. to pin a decomposer version).
    conversational_agent: ConversationalAgent | None = None
    # Milestone 50: this project's third real dependency, same "build
    # once, expensive per-session setup" shape as `rag_tool` -- a real
    # `DiagnosisTool` wraps Project 01's Flask app (one `create_app()` +
    # `test_client()` pair, not re-built per call). Eager (a plain
    # `default_factory`, not lazy like `conversational_agent`): building
    # it costs one `joblib.load()` of an already-trained, already-on-disk
    # model, not a cold-start pipeline, and no test double needs to avoid
    # paying that cost the way `_FailingRagTool` avoids satisfying
    # `MultiToolPlanner`'s tool-spec contract above.
    diagnosis_tool: DiagnosisTool = field(default_factory=lambda: DiagnosisTool())
    # Records every route this graph instance has chosen, in order --
    # purely for this milestone's own integration tests to assert the
    # skeleton's control flow end-to-end without reaching into the
    # tracer's internals. Kept even now that every route (but chitchat)
    # has a real per-route tool call behind it -- it's still a cheap,
    # direct way for a test to assert *which* branch a message took
    # without reaching into the tracer's internals.
    routed: list[str] = field(default_factory=list)

    def ensure_conversational_agent(self) -> ConversationalAgent:
        """Lazily builds (once) and caches `self.conversational_agent` --
        see the field's own docstring above for why this isn't a plain
        `default_factory`."""
        if self.conversational_agent is None:
            self.conversational_agent = build_default_conversational_agent(self.rag_tool)
        return self.conversational_agent


def build_default_rag_tool() -> RegistryDrivenRagTool:
    """Builds a `RegistryDrivenRagTool` against the active registered
    `answer_generator` version, from a fresh `ModelVersionRegistry` --
    mirroring the default `CapstoneGraphDeps.rag_tool` construction
    Milestone 45's own graph-builder scripts use for their own default
    dependency wiring."""
    registry: ModelVersionRegistry = build_default_registry()
    return RegistryDrivenRagTool(registry)


def build_default_conversational_agent(rag_tool: RegistryDrivenRagTool) -> ConversationalAgent:
    """Milestone 49: builds the agent/planning layer over this project's
    two real tools -- `rag_tool` (shared with the direct-call
    `research_question` path, never rebuilt here) and a brand-new
    `CalculatorTool` (this project's second real tool). Reuses Milestone
    45's `RegistryPlanningAgent`/`build_registry_planning_agent` and
    Milestone 37's `ConversationalAgent` completely unchanged -- the only
    thing genuinely new here is wiring them over *this* project's own
    tool instances instead of Milestone 45's own `build_default_raw_tools()`
    pair. A fresh `ModelVersionRegistry` resolves both the RAG answer-
    generator version (already pinned on `rag_tool` itself, so this
    registry only drives the decomposer here) and the decomposer version
    `RegistryPlanningAgent` uses to split a multi-step message -- the same
    "latest registered version, resolved once at construction" default
    every other `build_default_*` factory in this repo uses."""
    registry: ModelVersionRegistry = build_default_registry()
    tools = {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: rag_tool,
    }
    planning_agent: RegistryPlanningAgent = build_registry_planning_agent(registry, tools)
    return ConversationalAgent(planning_agent=planning_agent)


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


def _act_calculate(deps: CapstoneGraphDeps, message: str, step) -> dict[str, Any]:
    """Milestone 49: the calculate branch's real tool call, for a message
    that is *not* multi-step (see `_act_multi_step` for that case). Runs
    the message through the same agent/planning layer
    `ensure_conversational_agent()` builds -- `PlanningAgent`'s own
    documented single-sub-task pass-through contract (see Milestone 36's
    `planning_agent.py` docstring) means a one-sub-task message's
    `final_reply` is *exactly* what calling the recovery graph/
    `CalculatorTool` directly would produce, so this is a real tool call,
    not a second stub dressed up as one."""
    agent = deps.ensure_conversational_agent()
    turn = agent.send(message)
    step.outputs = {"tool_name": turn.tool_name, "is_multi_step": False, "reply_length": len(turn.final_reply)}
    return {"final_reply": turn.final_reply, "rag_sources": [], "rag_supporting_sentences": []}


def _act_multi_step(deps: CapstoneGraphDeps, message: str, step) -> dict[str, Any]:
    """Milestone 49's genuinely new capability: a message that decomposes
    into more than one sub-task (e.g. "What is RAG, and calculate 15 + 27")
    is handed whole to the agent/planning layer, which decomposes it
    (Milestone 36's `decompose_into_subtasks`, registry-resolved per
    `RegistryPlanningAgent`), routes each sub-task to whichever of this
    project's two real tools (or neither, falling through to a
    `DirectReply`) it needs (Milestone 32's `MultiToolPlanner`, via
    Milestone 34's unchanged single-turn recovery graph per sub-task), and
    synthesizes one combined, numbered reply (Milestone 36's
    `synthesize_final_reply`). No prior milestone in this project ever
    routed a single message to *more than one* tool -- `routing.py`'s own
    top-level `classify_route` picks exactly one branch per message, which
    is exactly the gap this node closes.

    `rag_sources`/`rag_supporting_sentences` are deliberately left empty
    here, the same documented simplification Milestone 45's own top-level
    `audit_output_node` uses for its `converse` node: at this layer there
    is one combined reply, not a single tool's per-source list, so
    `audit_output_node`'s independent scan runs against the rendered text
    only -- the real per-source scan already happened once, inside
    `RegistryDrivenRagTool.call` itself, for whichever sub-task (if any)
    actually used it."""
    agent = deps.ensure_conversational_agent()
    turn = agent.send(message)
    step.outputs = {"tool_name": turn.tool_name, "is_multi_step": True, "reply_length": len(turn.final_reply)}
    return {"final_reply": turn.final_reply, "rag_sources": [], "rag_supporting_sentences": []}


def _act_diagnosis_request(deps: CapstoneGraphDeps, message: str, step) -> dict[str, Any]:
    """Milestone 50: the diagnosis_request branch's real tool call.
    Unlike `calculate`/`research_question`, this route is never handed to
    the agent/planning layer's multi-step path (see `DiagnosisTool`'s own
    docstring for why) -- a diagnosis request's structured `key=value`
    feature payload is parsed straight out of the message
    (`extract_feature_payload`) and handed to `deps.diagnosis_tool`
    directly, the same one-tool-call shape `_act_research_question` already
    uses for `rag_tool`. A message missing one or more of the 30 required
    features is a real, expected validation failure (see
    `DiagnosisTool.call`'s own docstring) -- reported back as a clear reply
    naming exactly which features are missing, never a crash."""
    features = extract_feature_payload(message)
    result = deps.diagnosis_tool.call({"features": features})
    if not result.ok:
        step.outputs = {"ok": False, "error": result.error}
        return {
            "final_reply": _DIAGNOSIS_UNAVAILABLE_REPLY.format(reason=result.error),
            "rag_sources": [],
            "rag_supporting_sentences": [],
        }

    output = result.output
    reply = (
        f"Predicted diagnosis: {output['predicted_label']} "
        f"(model: {output['model_name']}, "
        f"P(malignant)={output['probability_malignant']:.4f}, "
        f"P(benign)={output['probability_benign']:.4f})"
    )
    step.outputs = {
        "ok": True,
        "predicted_label": output.get("predicted_label"),
        "model_name": output.get("model_name"),
    }
    return {"final_reply": reply, "rag_sources": [], "rag_supporting_sentences": []}


def act_node(deps: CapstoneGraphDeps):
    """Per-route dispatch. A message that decomposes into more than one
    sub-task (Milestone 49) is handed whole to the agent/planning layer
    regardless of which single route `route_node` chose for it (that
    choice was only ever "which tool would a *single*-intent reading of
    this message need" -- see `routing.py`); `diagnosis_request` is
    deliberately excluded from this multi-step pre-check (see
    `_act_diagnosis_request`'s own docstring). Otherwise: `research_question`
    calls the real Milestone 48 `RegistryDrivenRagTool` directly;
    `calculate` calls the real Milestone 49 `CalculatorTool`, also via the
    agent/planning layer (single-sub-task pass-through, see
    `_act_calculate`); `diagnosis_request` calls the real Milestone 50
    `DiagnosisTool` directly; `chitchat` has a fixed reply. This node's
    *name* and position in the graph do not change as each route's stub is
    replaced in turn -- as of Milestone 50, every route but `chitchat` now
    has a real tool call behind it."""

    def _node(state: dict[str, Any]) -> dict[str, Any]:
        route = state.get("route", CHITCHAT_ROUTE)
        message = state["effective_message"]
        with deps.tracer.step("act", "per-route dispatch -- real tool calls wired in route by route", {"route": route}) as step:
            if route in (RESEARCH_ROUTE, CALCULATE_ROUTE) and len(decompose_into_subtasks(message)) > 1:
                result = _act_multi_step(deps, message, step)
            elif route == RESEARCH_ROUTE:
                result = _act_research_question(deps, message, step)
            elif route == CALCULATE_ROUTE:
                result = _act_calculate(deps, message, step)
            elif route == DIAGNOSIS_ROUTE:
                result = _act_diagnosis_request(deps, message, step)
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
