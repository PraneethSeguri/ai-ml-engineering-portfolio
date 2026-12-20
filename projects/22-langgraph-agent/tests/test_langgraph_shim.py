"""Tests for the `langgraph_shim` reimplementation itself -- independent of
the agent graph -- covering linear edges, conditional edges, cycles (a
retry-shaped loop), the merge-partial-state-update contract, and the
recursion-limit guard against a conditional edge that never exits."""
from __future__ import annotations

import pytest
from langgraph_shim import END, START, GraphRecursionError, StateGraph


def test_linear_graph_runs_nodes_in_order_and_merges_updates():
    graph = StateGraph(dict)
    graph.add_node("a", lambda s: {"a_ran": True})
    graph.add_node("b", lambda s: {"b_ran": True, "seen_a": s.get("a_ran")})
    graph.add_edge(START, "a")
    graph.add_edge("a", "b")
    graph.add_edge("b", END)

    result = graph.compile().invoke({"x": 1})

    assert result["x"] == 1  # original state preserved
    assert result["a_ran"] is True
    assert result["b_ran"] is True
    assert result["seen_a"] is True  # b's node function saw a's update
    assert result["__trace__"] == ["a", "b"]


def test_conditional_edge_routes_to_the_correct_branch():
    graph = StateGraph(dict)
    graph.add_node("route", lambda s: {})
    graph.add_node("left", lambda s: {"branch": "left"})
    graph.add_node("right", lambda s: {"branch": "right"})
    graph.add_edge(START, "route")
    graph.add_conditional_edges(
        "route", lambda s: s["choice"], {"go_left": "left", "go_right": "right"}
    )
    graph.add_edge("left", END)
    graph.add_edge("right", END)
    compiled = graph.compile()

    assert compiled.invoke({"choice": "go_left"})["branch"] == "left"
    assert compiled.invoke({"choice": "go_right"})["branch"] == "right"


def test_conditional_edge_without_path_map_uses_returned_name_directly():
    graph = StateGraph(dict)
    graph.add_node("route", lambda s: {})
    graph.add_node("only_path", lambda s: {"hit": True})
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", lambda s: "only_path")  # no path_map
    graph.add_edge("only_path", END)

    result = graph.compile().invoke({})
    assert result["hit"] is True


def test_self_loop_retries_until_condition_flips_then_exits():
    """A node that re-visits itself via a conditional edge -- the exact
    shape `agent_graph.py`'s execute_tool -> execute_tool retry edge
    uses -- must actually loop, accumulate state across visits, and exit
    cleanly once its own condition says to stop."""
    graph = StateGraph(dict)

    def counter_node(state):
        return {"count": state.get("count", 0) + 1}

    graph.add_node("counter", counter_node)
    graph.add_edge(START, "counter")
    graph.add_conditional_edges(
        "counter",
        lambda s: "counter" if s["count"] < 3 else "done",
        {"counter": "counter", "done": END},
    )

    result = graph.compile().invoke({})
    assert result["count"] == 3
    assert result["__trace__"] == ["counter", "counter", "counter"]


def test_recursion_limit_raises_graph_recursion_error_on_infinite_loop():
    graph = StateGraph(dict)
    graph.add_node("spin", lambda s: {})
    graph.add_edge(START, "spin")
    graph.add_conditional_edges("spin", lambda s: "spin", {"spin": "spin"})
    compiled = graph.compile()

    with pytest.raises(GraphRecursionError, match="recursion_limit"):
        compiled.invoke({}, config={"recursion_limit": 5})


def test_default_recursion_limit_also_catches_infinite_loop_without_config():
    graph = StateGraph(dict)
    graph.add_node("spin", lambda s: {})
    graph.add_edge(START, "spin")
    graph.add_conditional_edges("spin", lambda s: "spin", {"spin": "spin"})

    with pytest.raises(GraphRecursionError):
        graph.compile().invoke({})


def test_node_with_no_outgoing_edge_implicitly_ends():
    graph = StateGraph(dict)
    graph.add_node("only", lambda s: {"done": True})
    graph.add_edge(START, "only")
    # no explicit edge to END registered for "only"

    result = graph.compile().invoke({})
    assert result["done"] is True


def test_compile_rejects_graph_with_no_entry_point():
    graph = StateGraph(dict)
    graph.add_node("a", lambda s: {})

    with pytest.raises(ValueError, match="entry point"):
        graph.compile()


def test_compile_rejects_edge_to_unregistered_node():
    graph = StateGraph(dict)
    graph.add_node("a", lambda s: {})
    graph.add_edge(START, "a")
    graph.add_edge("a", "nonexistent")

    with pytest.raises(ValueError, match="nonexistent"):
        graph.compile()


def test_compile_rejects_conditional_edge_target_to_unregistered_node():
    graph = StateGraph(dict)
    graph.add_node("a", lambda s: {})
    graph.add_edge(START, "a")
    graph.add_conditional_edges("a", lambda s: "x", {"x": "nonexistent"})

    with pytest.raises(ValueError, match="nonexistent"):
        graph.compile()


def test_add_node_rejects_reserved_names():
    graph = StateGraph(dict)
    with pytest.raises(ValueError, match="reserved"):
        graph.add_node(START, lambda s: {})
    with pytest.raises(ValueError, match="reserved"):
        graph.add_node(END, lambda s: {})


def test_add_node_rejects_duplicate_registration():
    graph = StateGraph(dict)
    graph.add_node("a", lambda s: {})
    with pytest.raises(ValueError, match="already registered"):
        graph.add_node("a", lambda s: {})


def test_invoke_raises_on_edge_to_node_not_actually_present_at_runtime():
    # This can't happen via the public builder (compile() validates it),
    # but CompiledGraph.invoke's own node-lookup guard is exercised
    # directly here for completeness.
    graph = StateGraph(dict)
    graph.add_node("a", lambda s: {})
    graph.add_edge(START, "a")
    compiled = graph.compile()
    compiled._edges["a"] = ["ghost"]  # simulate a corrupted internal table

    with pytest.raises(KeyError, match="ghost"):
        compiled.invoke({})
