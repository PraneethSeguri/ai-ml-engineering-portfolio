"""Milestone 33: model Milestone 32's `MultiToolAgent` as an explicit graph
(state machine) using the `langgraph_shim` reimplementation of the real
`langgraph.graph` API, with a real, tested error/retry path.

Milestone 32's `MultiToolAgent.handle()` was one Python method doing
"plan -> select tool -> execute -> render" as a straight-line sequence of
statements. This milestone expresses the *same* logic -- same planner, same
tools, same final-reply rendering -- as named nodes and explicit edges, the
way a real LangGraph agent is built:

    START -> plan -> (conditional) -> direct_reply -> END
                   -> (conditional) -> execute_tool -> (conditional) -> render -> END
                                                      -> (conditional) -> execute_tool  [retry loop]
                                                      -> (conditional) -> give_up -> render -> END

The one genuinely new piece of behavior a straight-line method never had:
`execute_tool` now distinguishes a *transient* tool failure (the tool
raised an exception, which this graph treats as a timeout/crash-style
fault) from an *ordinary* tool failure (the tool ran fine and returned
`ToolResult(ok=False, ...)` for a real reason, e.g. division by zero or a
bad argument). Only transient failures are retried, up to `max_retries`
times, via a real conditional self-edge back onto `execute_tool`; once
retries are exhausted, a dedicated `give_up` node records that honestly
before handing off to `render`. An ordinary tool failure (not transient)
goes straight to `render` unchanged, exactly like Milestone 32 did --
retrying "5 / 0" would never succeed, so this graph doesn't pretend
otherwise.

Honesty note on "transient": no hosted LLM or real network-bound tool is
reachable from this account (documented repeatedly since Milestone 3), so
neither of Milestone 31/32's real tools (`CalculatorTool`,
`RagQueryTool`, which itself calls a real in-process Flask app, not a
network) actually produces network-style transient failures on its own.
`execute_tool` classifies *any exception a tool call raises* as transient
(a real, defensible choice -- an uncaught exception from a tool is exactly
what a timeout or a crashed downstream dependency looks like from the
caller's side), and this milestone's tests inject a real `FlakyTool`
wrapper (see `tests/test_agent_graph.py`) that deliberately raises for its
first N calls to exercise that path end-to-end, rather than only asserting
it on paper.
"""
from __future__ import annotations

from typing import Any, Protocol, TypedDict

from graph_access import DirectReply, FunctionCall, MultiToolPlanner, ToolResult
from langgraph_shim import END, START, StateGraph

DEFAULT_MAX_RETRIES = 2


class Tool(Protocol):
    """Same minimal interface Milestones 31-32 already defined: a `spec`
    for the planner and a real `call()` for execution."""

    spec: Any

    def call(self, arguments: dict[str, Any]) -> ToolResult: ...


class AgentState(TypedDict, total=False):
    """The graph's shared state. Every node reads from this and returns a
    partial dict the runtime merges back in (see `langgraph_shim`)."""

    user_message: str
    plan: FunctionCall | DirectReply
    tool_name: str | None
    tool_result: ToolResult | None
    attempts: int
    max_retries: int
    retries_exhausted: bool
    final_reply: str
    trace: list[str]


def _is_transient(error: str | None) -> bool:
    return bool(error) and error.startswith("transient:")


def build_agent_graph(
    tools: dict[str, Tool],
    planner: MultiToolPlanner,
    max_retries: int = DEFAULT_MAX_RETRIES,
):
    """Build (but do not compile) the node functions and wire them into a
    `StateGraph`, then return the compiled graph. Kept as one function
    (rather than a class) because, unlike `MultiToolAgent`, a compiled
    `langgraph` graph *is* the object you call `.invoke()` on -- there is
    no separate "agent" wrapper to add.
    """
    if not tools:
        raise ValueError("build_agent_graph requires at least one tool")

    def plan_node(state: AgentState) -> dict[str, Any]:
        plan = planner.plan(state["user_message"])
        tool_name = plan.name if isinstance(plan, FunctionCall) else None
        return {
            "plan": plan,
            "tool_name": tool_name,
            "attempts": 0,
            "max_retries": state.get("max_retries", max_retries),
            "retries_exhausted": False,
        }

    def route_after_plan(state: AgentState) -> str:
        return "direct_reply" if isinstance(state["plan"], DirectReply) else "execute_tool"

    def direct_reply_node(state: AgentState) -> dict[str, Any]:
        plan = state["plan"]
        if not isinstance(plan, DirectReply):
            raise TypeError(f"direct_reply_node reached with a non-DirectReply plan: {plan!r}")
        return {"final_reply": plan.text}

    def execute_tool_node(state: AgentState) -> dict[str, Any]:
        plan = state["plan"]
        if not isinstance(plan, FunctionCall):
            raise TypeError(f"execute_tool_node reached with a non-FunctionCall plan: {plan!r}")
        attempts = state.get("attempts", 0) + 1
        tool = tools.get(plan.name)
        if tool is None:
            result = ToolResult(
                tool_name=plan.name,
                arguments=plan.arguments,
                ok=False,
                error=f"planner selected unknown tool '{plan.name}'; known tools: {sorted(tools)}",
            )
            return {"tool_result": result, "attempts": attempts}
        try:
            result = tool.call(plan.arguments)
        except Exception as exc:  # noqa: BLE001 -- intentionally broad: any
            # uncaught tool exception is treated as a transient fault, see
            # module docstring's honesty note.
            result = ToolResult(
                tool_name=plan.name,
                arguments=plan.arguments,
                ok=False,
                error=f"transient: tool raised {type(exc).__name__}: {exc}",
            )
        return {"tool_result": result, "attempts": attempts}

    def route_after_tool(state: AgentState) -> str:
        result = state["tool_result"]
        if result is None:
            raise RuntimeError("route_after_tool reached with no tool_result set")
        if result.ok:
            return "render"
        if _is_transient(result.error) and state["attempts"] < state["max_retries"]:
            return "execute_tool"
        if _is_transient(result.error):
            return "give_up"
        return "render"

    def give_up_node(state: AgentState) -> dict[str, Any]:
        result = state["tool_result"]
        if result is None:
            raise RuntimeError("give_up_node reached with no tool_result set")
        exhausted = ToolResult(
            tool_name=result.tool_name,
            arguments=result.arguments,
            ok=False,
            error=(
                f"gave up after {state['attempts']} attempt(s) "
                f"(max_retries={state['max_retries']}); last error: {result.error}"
            ),
        )
        return {"tool_result": exhausted, "retries_exhausted": True}

    def render_node(state: AgentState) -> dict[str, Any]:
        result = state.get("tool_result")
        if result is None:
            # direct_reply never sets tool_result; render is unreachable
            # from that branch, but keep this defensive for safety.
            return {}
        if not result.ok:
            return {"final_reply": f"I couldn't get an answer: {result.error}"}
        if state.get("tool_name") == MultiToolPlanner.CALCULATE_TOOL_NAME:
            expression = result.output.get("expression", result.arguments.get("expression", ""))
            value = result.output.get("result")
            return {"final_reply": f"{expression} = {value}"}
        answer = result.output.get("answer", "")
        sources = result.output.get("sources", [])
        grounded = result.output.get("grounded", False)
        if not grounded:
            return {
                "final_reply": (
                    f"{answer}\n\n(Note: this answer was not confidently grounded "
                    "in the indexed documents.)"
                )
            }
        if sources:
            return {"final_reply": f"{answer}\n\nSource(s): {', '.join(sources)}"}
        return {"final_reply": answer}

    graph = StateGraph(AgentState)
    graph.add_node("plan", plan_node)
    graph.add_node("direct_reply", direct_reply_node)
    graph.add_node("execute_tool", execute_tool_node)
    graph.add_node("give_up", give_up_node)
    graph.add_node("render", render_node)

    graph.add_edge(START, "plan")
    graph.add_conditional_edges(
        "plan",
        route_after_plan,
        {"direct_reply": "direct_reply", "execute_tool": "execute_tool"},
    )
    graph.add_conditional_edges(
        "execute_tool",
        route_after_tool,
        {"render": "render", "execute_tool": "execute_tool", "give_up": "give_up"},
    )
    graph.add_edge("give_up", "render")
    graph.add_edge("direct_reply", END)
    graph.add_edge("render", END)

    return graph.compile()


def build_default_agent_graph(tools: dict[str, Tool], max_retries: int = DEFAULT_MAX_RETRIES):
    """Build the graph with a `MultiToolPlanner` wired the same way
    Milestone 32's `build_default_agent()` wires `MultiToolAgent` -- known
    topic keywords derived live from Milestone 16's real indexed corpus,
    never hand-typed."""
    from graph_access import derive_topic_keywords

    tool_specs = {name: tool.spec for name, tool in tools.items()}
    planner = MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())
    return build_agent_graph(tools, planner, max_retries=max_retries)


def run(graph, user_message: str, max_retries: int = DEFAULT_MAX_RETRIES) -> AgentState:
    """Convenience wrapper: invoke a compiled agent graph for one message,
    starting from a fresh state. Mirrors `MultiToolAgent.handle()`'s
    call shape (one message in, one full result out) for easy side-by-side
    comparison."""
    result = graph.invoke({"user_message": user_message, "max_retries": max_retries})
    return result  # type: ignore[return-value]
