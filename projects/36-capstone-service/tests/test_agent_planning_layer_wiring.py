"""Milestone 49 -- dedicated integration tests for wiring the agent/
planning layer (`RegistryPlanningAgent` + `ConversationalAgent` memory +
`Tracer`, all reused unchanged from Milestone 45) into this project's own
`act` node. The Milestone 46 design doc's own spec for this milestone:
"now sitting *inside* the new `act` node so multi-step requests ...
get decomposed and routed per sub-task."

`test_capstone_graph.py` already covers the basic single-intent route
matrix (now updated for Milestone 49's real `calculate` branch); this file
goes deeper on the genuinely new capability: a single message that
actually needs *more than one* of this project's two real tools.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from capstone_access import ConversationalAgent  # noqa: E402
from capstone_graph import build_default_conversational_agent, run_capstone_turn  # noqa: E402
from routing import CALCULATE_ROUTE, RESEARCH_ROUTE  # noqa: E402


def test_build_default_conversational_agent_returns_a_real_conversational_agent(deps):
    agent = build_default_conversational_agent(deps.rag_tool)
    assert isinstance(agent, ConversationalAgent)


def test_multi_step_message_is_decomposed_and_each_subtask_routed_to_its_own_tool(
    compiled_graph, tracer
):
    """The exact Milestone 49 spec check: a message that needs *both* real
    tools gets split into sub-tasks, each one answered by the tool it
    actually needs, and combined into one synthesized, numbered reply --
    something no single-route `classify_route` decision could ever
    produce on its own."""
    state = run_capstone_turn(compiled_graph, "What is RAG, and calculate 15 + 27")

    assert state["blocked"] is False
    assert "[stub]" not in state["final_reply"]
    # Milestone 36's synthesized-reply contract: one numbered line per
    # sub-task, in original order.
    assert state["final_reply"].startswith("1. ")
    assert "\n2. " in state["final_reply"]
    assert "15 + 27 = 42" in state["final_reply"]
    assert "Retrieval-Augmented Generation" in state["final_reply"] or "RAG" in state["final_reply"]
    # Still exactly one `act` step per turn -- the decomposition and
    # per-subtask tool routing happen *inside* that one node, not as
    # separate graph nodes/steps.
    node_types = [e.step_type for e in tracer.events]
    assert node_types == ["security_gate", "route", "act", "audit_output"]


def test_multi_step_routing_is_independent_of_which_single_top_level_route_was_chosen(
    compiled_graph,
):
    """`routing.classify_route` only ever picks *one* branch for the whole
    message (arithmetic beats a question, see `routing.py`'s own priority
    order) -- but the real sub-task routing inside `act_node` must still
    reach the RAG tool for a message whose *top-level* route came back
    `"calculate"` (because it happens to contain a literal arithmetic
    expression), proving the multi-step path isn't gated on which single
    route was picked upstream."""
    state = run_capstone_turn(compiled_graph, "What is RAG, and calculate 9 + 6")

    assert state["route"] == CALCULATE_ROUTE  # the single-route classifier's pick
    assert "9 + 6 = 15" in state["final_reply"]
    assert "Retrieval-Augmented Generation" in state["final_reply"]


def test_single_subtask_research_question_still_takes_the_direct_tool_call_path(
    compiled_graph, deps
):
    """A plain, non-multi-step research question must *not* pay the cost
    of building the agent/planning layer at all -- `_act_research_question`
    (Milestone 48, unchanged) still answers it directly. Proven by
    asserting `deps.conversational_agent` is never built for this turn."""
    state = run_capstone_turn(compiled_graph, "What is a vector database?")

    assert state["route"] == RESEARCH_ROUTE
    assert deps.conversational_agent is None


def test_conversational_agent_is_built_once_and_reused_across_turns(deps, compiled_graph):
    """Same "expensive setup paid once" discipline Milestone 48's own
    `rag_tool` reuse test proves: the agent/planning layer is built lazily
    on first real use, then cached on `deps` and reused for every later
    turn that needs it, in this same session."""
    assert deps.conversational_agent is None

    run_capstone_turn(compiled_graph, "What is RAG, and calculate 1 + 1")
    agent_after_first_multi_step_turn = deps.conversational_agent
    assert agent_after_first_multi_step_turn is not None

    run_capstone_turn(compiled_graph, "What is embedding, and calculate 2 + 2")
    assert deps.conversational_agent is agent_after_first_multi_step_turn


def test_conversational_memory_carries_a_numeric_result_across_two_capstone_turns(
    deps, compiled_graph
):
    """Milestone 37's "that"/"it" memory, reused unchanged, genuinely
    carries state across two *separate* top-level capstone turns -- not
    just within one `ConversationalAgent.run()` call -- because
    `deps.conversational_agent` is the same cached object both times.
    (A natural-language-only follow-up like "multiply that by 2" has no
    literal arithmetic expression and isn't phrased as a question, so
    `routing.classify_route` sends it to `chitchat` before it ever reaches
    the agent layer -- a real, pre-existing limitation of the top-level
    router this milestone does not change or hide; this test instead
    proves memory updates correctly whenever the agent layer *is* reached,
    the thing Milestone 49 actually wires in.)"""
    first_state = run_capstone_turn(compiled_graph, "What is RAG, and calculate 9 + 6")
    assert "9 + 6 = 15" in first_state["final_reply"]
    assert deps.conversational_agent.memory.last_numeric_result == 15.0

    run_capstone_turn(compiled_graph, "What is embedding, and calculate 100 + 1")
    assert deps.conversational_agent.memory.last_numeric_result == 101.0


def test_multi_step_reply_scan_degrades_to_empty_source_lists_like_milestone_45s_converse_node(
    compiled_graph,
):
    """Documented simplification (same one Milestone 45's own top-level
    `audit_output_node` already uses for its single `converse` node): a
    multi-step turn's `rag_sources`/`rag_supporting_sentences` are left
    empty even when one of its sub-tasks did call the real RAG tool,
    because at this layer there is one combined, synthesized reply, not a
    single tool's per-source list. The independent `audit_output` scan
    still runs against the full rendered text either way."""
    state = run_capstone_turn(compiled_graph, "What is RAG, and calculate 3 + 3")

    assert state["rag_sources"] == []
    assert state["rag_supporting_sentences"] == []
    assert "output_scan" in state
    assert state["output_scan"]["is_flagged"] is False
