"""Milestone 48 -- dedicated integration tests for wiring Milestone 45's
`RegistryDrivenRagTool` into this project's own `route="research_question"`
branch. The Milestone 46 design doc's own spec for this milestone:
"Integration test: a real research-corpus question produces a cited,
guardrail-passed answer through the *new* top-level graph, not just the
Milestone 45 graph directly." `test_capstone_graph.py`'s
`test_research_question_takes_the_research_branch` already covers the
basic happy path as part of the full route matrix; this file goes deeper
on the RAG-specific behavior: real grounded answers through *this*
project's graph, different questions producing genuinely different
answers (proving a live pipeline, not a fixed string), the audit layer
seeing the tool's real sources, per-session tool reuse, and the
RAG-unavailable fallback path when the tool reports a real failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_access import (  # noqa: E402
    ModelVersionRegistry,
    RegistryDrivenRagTool,
    ToolResult,
    build_default_registry,
)
from capstone_graph import (  # noqa: E402
    CapstoneGraphDeps,
    build_capstone_graph,
    build_default_rag_tool,
    run_capstone_turn,
)
from routing import RESEARCH_ROUTE  # noqa: E402


def test_build_default_rag_tool_returns_a_real_registry_driven_tool():
    tool = build_default_rag_tool()
    try:
        assert isinstance(tool, RegistryDrivenRagTool)
        registry = build_default_registry()
        assert tool.resolved_version == registry.get_active_version_id(
            __import__("capstone_access").ANSWER_GENERATOR_COMPONENT
        )
    finally:
        tool.close()


def test_real_research_question_produces_a_cited_grounded_answer_through_this_graph(
    compiled_graph, tracer
):
    """The exact Milestone 48 spec check from the design doc: a real
    research-corpus question, run through *this project's own* top-level
    graph (security_gate -> route -> act -> audit_output), produces a
    cited, guardrail-passed answer -- not a stub, and not asserted only
    against Milestone 45's own separate graph."""
    state = run_capstone_turn(compiled_graph, "What is retrieval-augmented generation?")

    assert state["route"] == RESEARCH_ROUTE
    assert state["blocked"] is False
    assert "[stub]" not in state["final_reply"]
    assert len(state["final_reply"]) > 0
    assert state["rag_sources"], "a real research question should cite at least one source"
    assert "Sources:" in state["final_reply"]
    # Guardrail-passed: the independent audit_output scan (Milestone 43,
    # now fed the real sources/supporting sentences -- see
    # capstone_graph.audit_output_node) reports clean for genuine corpus
    # content.
    assert state["output_scan"]["is_flagged"] is False
    node_types = [e.step_type for e in tracer.events]
    assert node_types == ["security_gate", "route", "act", "audit_output"]


def test_different_research_questions_produce_genuinely_different_answers(compiled_graph):
    """Proves a live pipeline is actually being queried per-question, not
    a cached/fixed reply -- mirrors Milestone 34's own
    `test_v1_and_v2_answer_generator_versions_differ` discipline of
    asserting on a real, measured difference rather than just "it ran."
    """
    state_a = run_capstone_turn(compiled_graph, "What is retrieval-augmented generation?")
    state_b = run_capstone_turn(compiled_graph, "How does embedding work?")

    assert state_a["final_reply"] != state_b["final_reply"]
    assert state_a["rag_sources"] != state_b["rag_sources"] or state_a["final_reply"] != state_b["final_reply"]


def test_rag_tool_is_built_once_and_reused_across_turns(deps, compiled_graph):
    """`CapstoneGraphDeps.rag_tool` is a per-session dependency (the
    "expensive cold start paid once" discipline every RAG tool in this
    repo follows) -- two different research_question turns against the
    same compiled graph must hit the exact same tool instance, not a
    fresh pipeline cold-start per turn."""
    rag_tool_before = deps.rag_tool
    run_capstone_turn(compiled_graph, "What is a vector database?")
    run_capstone_turn(compiled_graph, "What is retrieval-augmented generation?")
    assert deps.rag_tool is rag_tool_before


class _FailingRagTool:
    """A fake `RegistryDrivenRagTool` stand-in that always reports a real
    tool failure (`ok=False`), so `_act_research_question`'s fallback-reply
    path (never crash the turn on a bad retrieval) is exercised directly,
    the same way Milestone 34's own
    `test_invalid_arguments_return_ok_false_without_building_a_question`
    exercises the real tool's own error path rather than only its happy
    path."""

    def call(self, arguments):
        return ToolResult(
            tool_name="query_knowledge_base",
            arguments=arguments,
            ok=False,
            error="simulated pipeline failure for Milestone 48's fallback-path test",
        )

    def close(self):
        pass


def test_rag_tool_failure_falls_back_to_a_safe_reply_instead_of_crashing():
    from capstone_access import Tracer
    from capstone_graph import CapstoneGraphDeps as _Deps

    tracer = Tracer()
    deps = _Deps(tracer=tracer, rag_tool=_FailingRagTool())
    graph = build_capstone_graph(deps)

    state = run_capstone_turn(graph, "What is retrieval-augmented generation?")

    assert state["route"] == RESEARCH_ROUTE
    assert state["blocked"] is False
    assert "couldn't find a grounded answer" in state["final_reply"]
    assert "simulated pipeline failure" in state["final_reply"]
    assert state["rag_sources"] == []
    # The turn still completes and still gets audited -- a tool failure is
    # not a crash.
    assert "output_scan" in state


def test_rag_tool_can_be_pinned_to_a_specific_answer_generator_version():
    """A caller (or a future milestone's test) can still override
    `CapstoneGraphDeps.rag_tool` to pin a specific registered version,
    exactly as Milestone 34's own `registry_rag_tool.py` supports --
    proving this project's default-factory field doesn't lock callers out
    of that seam."""
    from capstone_access import Tracer, build_registry_driven_rag_tool

    registry: ModelVersionRegistry = build_default_registry()
    pinned_tool = build_registry_driven_rag_tool(registry, answer_generator_version="v1")
    try:
        deps = CapstoneGraphDeps(tracer=Tracer(), rag_tool=pinned_tool)
        graph = build_capstone_graph(deps)

        state = run_capstone_turn(graph, "How does embedding work?")

        assert state["route"] == RESEARCH_ROUTE
        assert pinned_tool.resolved_version == "v1"
    finally:
        pinned_tool.close()
