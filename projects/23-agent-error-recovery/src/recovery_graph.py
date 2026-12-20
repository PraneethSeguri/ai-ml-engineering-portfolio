"""Milestone 34: agent error recovery -- inject bad tool output and
timeouts (in addition to Milestone 33's raised-exception failures) and
prove the agent retries and then *falls back* correctly, with tests.

This builds directly on Milestone 33's `agent_graph.py` graph shape
(`plan -> direct_reply | execute_tool -> render`, with a retry self-edge on
`execute_tool`) but changes two things that milestone explicitly left for
"a future day":

1. **More failure classes feed the same retry loop.** Milestone 33's
   `execute_tool_node` only ever produced one retryable failure class --
   `"transient: ..."`, from a caught exception. This graph's
   `execute_tool_node` produces three:
     - `"transient: ..."`   -- the tool call raised an exception (same as
       Milestone 33).
     - `"timeout: ..."`     -- the tool call did not finish within
       `timeout_seconds` (new; enforced by `timeout_wrapper.call_with_timeout`,
       a real wall-clock deadline around the call, not just a tool that
       happens to raise `TimeoutError` itself).
     - `"invalid_output: ..."` -- the tool call returned `ok=True` with a
       malformed `output` payload (new; caught by `output_validation.py`'s
       per-tool schema check, run *after* a call the tool itself reported
       as successful).
   All three are retried up to `max_retries` times, exactly like
   Milestone 33's single failure class was. A failure that is none of
   these (e.g. division by zero, an unknown tool, a bad argument) is
   still never retried -- retrying a deterministic failure can't succeed,
   the same honesty rule Milestone 33 already established.

2. **Falling back is a distinct, tool-specific outcome from giving up.**
   Milestone 33's `give_up_node` just recorded the exhaustion and handed
   off to `render_node`, which rendered *any* non-ok result as the same
   generic `"I couldn't get an answer: {error}"` string regardless of
   which tool or failure kind was involved. This graph's `fallback_node`
   instead produces a real, pre-written, tool-specific degraded response
   (`fallback_messages`, keyed by tool name, with a generic default) --
   the same idea a production agent uses to degrade gracefully (a canned,
   honest "that capability is temporarily unavailable" message) rather
   than surface a raw internal error string to the end user. `fallback`
   is its own graph node, reachable only once retries are exhausted, and
   is tested separately from the ordinary `render` success/fatal-failure
   path.
"""
from __future__ import annotations

from typing import Any, Protocol, TypedDict

from output_validation import build_output_validators
from recovery_access import (
    END,
    START,
    DirectReply,
    FunctionCall,
    MultiToolPlanner,
    StateGraph,
    ToolResult,
)
from timeout_wrapper import ToolTimeoutError, call_with_timeout

DEFAULT_MAX_RETRIES = 2
DEFAULT_TIMEOUT_SECONDS = 2.0
DEFAULT_FALLBACK_MESSAGE = (
    "I'm temporarily unable to complete that request. Please try again shortly."
)

# Prefixes `route_after_tool`/`fallback_node` recognize as retryable. Any
# other `ToolResult.error` is treated as a fatal, non-retryable failure.
_RETRYABLE_PREFIXES = ("transient:", "timeout:", "invalid_output:")


class Tool(Protocol):
    spec: Any

    def call(self, arguments: dict[str, Any]) -> ToolResult: ...


class RecoveryAgentState(TypedDict, total=False):
    user_message: str
    plan: FunctionCall | DirectReply
    tool_name: str | None
    tool_result: ToolResult | None
    attempts: int
    max_retries: int
    retries_exhausted: bool
    failure_kind: str | None
    final_reply: str


def _failure_kind(error: str | None) -> str | None:
    """`"transient: boom"` -> `"transient"`, `None` if `error` doesn't
    start with a known retryable prefix (including `error is None`)."""
    if not error:
        return None
    for prefix in _RETRYABLE_PREFIXES:
        if error.startswith(prefix):
            return prefix.rstrip(":")
    return None


def _is_retryable(error: str | None) -> bool:
    return _failure_kind(error) is not None


def build_recovery_agent_graph(
    tools: dict[str, Tool],
    planner: MultiToolPlanner,
    max_retries: int = DEFAULT_MAX_RETRIES,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    fallback_messages: dict[str, str] | None = None,
):
    """Build and compile the error-recovery agent graph.

    `fallback_messages` maps a real tool name to the exact degraded
    response to use once retries are exhausted for that tool; any tool not
    listed falls back to `DEFAULT_FALLBACK_MESSAGE`.
    """
    if not tools:
        raise ValueError("build_recovery_agent_graph requires at least one tool")
    fallback_messages = dict(fallback_messages or {})
    output_validators = build_output_validators(
        calculator_tool_name=next(
            (name for name in tools if name.startswith("calculat")), "calculate"
        ),
        rag_tool_name=next(
            (name for name in tools if "knowledge_base" in name or "rag" in name.lower()),
            "query_knowledge_base",
        ),
    )

    def plan_node(state: RecoveryAgentState) -> dict[str, Any]:
        plan = planner.plan(state["user_message"])
        tool_name = plan.name if isinstance(plan, FunctionCall) else None
        return {
            "plan": plan,
            "tool_name": tool_name,
            "attempts": 0,
            "max_retries": state.get("max_retries", max_retries),
            "retries_exhausted": False,
            "failure_kind": None,
        }

    def route_after_plan(state: RecoveryAgentState) -> str:
        return "direct_reply" if isinstance(state["plan"], DirectReply) else "execute_tool"

    def direct_reply_node(state: RecoveryAgentState) -> dict[str, Any]:
        plan = state["plan"]
        if not isinstance(plan, DirectReply):
            raise TypeError(f"direct_reply_node reached with a non-DirectReply plan: {plan!r}")
        return {"final_reply": plan.text}

    def execute_tool_node(state: RecoveryAgentState) -> dict[str, Any]:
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
                error=f"unknown_tool: planner selected unknown tool '{plan.name}'; known tools: {sorted(tools)}",
            )
            return {"tool_result": result, "attempts": attempts}

        try:
            result = call_with_timeout(tool, plan.arguments, timeout_seconds)
        except ToolTimeoutError as exc:
            result = ToolResult(
                tool_name=plan.name, arguments=plan.arguments, ok=False, error=f"timeout: {exc}"
            )
        except Exception as exc:  # noqa: BLE001 -- see Milestone 33's module docstring:
            # any uncaught tool exception is treated as transient.
            result = ToolResult(
                tool_name=plan.name,
                arguments=plan.arguments,
                ok=False,
                error=f"transient: tool raised {type(exc).__name__}: {exc}",
            )
        else:
            if result.ok:
                validator = output_validators.get(plan.name)
                if validator is not None:
                    reason = validator(result.output)
                    if reason is not None:
                        result = ToolResult(
                            tool_name=plan.name,
                            arguments=plan.arguments,
                            ok=False,
                            error=f"invalid_output: {reason}",
                        )
        return {"tool_result": result, "attempts": attempts}

    def route_after_tool(state: RecoveryAgentState) -> str:
        result = state["tool_result"]
        if result is None:
            raise RuntimeError("route_after_tool reached with no tool_result set")
        if result.ok:
            return "render"
        if _is_retryable(result.error) and state["attempts"] < state["max_retries"]:
            return "execute_tool"
        if _is_retryable(result.error):
            return "fallback"
        return "render"

    def fallback_node(state: RecoveryAgentState) -> dict[str, Any]:
        result = state["tool_result"]
        if result is None:
            raise RuntimeError("fallback_node reached with no tool_result set")
        kind = _failure_kind(result.error)
        message = fallback_messages.get(result.tool_name, DEFAULT_FALLBACK_MESSAGE)
        exhausted = ToolResult(
            tool_name=result.tool_name,
            arguments=result.arguments,
            ok=False,
            error=(
                f"gave up after {state['attempts']} attempt(s) "
                f"(max_retries={state['max_retries']}, failure_kind={kind}); "
                f"last error: {result.error}"
            ),
        )
        return {
            "tool_result": exhausted,
            "retries_exhausted": True,
            "failure_kind": kind,
            "final_reply": message,
        }

    def render_node(state: RecoveryAgentState) -> dict[str, Any]:
        result = state.get("tool_result")
        if result is None:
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

    graph = StateGraph(RecoveryAgentState)
    graph.add_node("plan", plan_node)
    graph.add_node("direct_reply", direct_reply_node)
    graph.add_node("execute_tool", execute_tool_node)
    graph.add_node("fallback", fallback_node)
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
        {"render": "render", "execute_tool": "execute_tool", "fallback": "fallback"},
    )
    # Fallback produces its own final_reply directly (a tool-specific
    # degraded response), so it goes straight to END rather than back
    # through `render`, which would overwrite it with the generic
    # "I couldn't get an answer: ..." string -- that's the real,
    # observable difference between "falling back" and merely "giving up"
    # this milestone asks for.
    graph.add_edge("fallback", END)
    graph.add_edge("direct_reply", END)
    graph.add_edge("render", END)

    return graph.compile()


def build_default_recovery_agent_graph(
    tools: dict[str, Tool],
    max_retries: int = DEFAULT_MAX_RETRIES,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    fallback_messages: dict[str, str] | None = None,
):
    """Build the graph with a `MultiToolPlanner` wired the same way
    Milestones 32/33's `build_default_agent()`/`build_default_agent_graph()`
    do -- known topic keywords derived live from Milestone 16's real
    indexed corpus, never hand-typed."""
    from recovery_access import derive_topic_keywords

    tool_specs = {name: tool.spec for name, tool in tools.items()}
    planner = MultiToolPlanner(tool_specs=tool_specs, known_topic_keywords=derive_topic_keywords())
    return build_recovery_agent_graph(
        tools,
        planner,
        max_retries=max_retries,
        timeout_seconds=timeout_seconds,
        fallback_messages=fallback_messages,
    )


def run(
    graph, user_message: str, max_retries: int = DEFAULT_MAX_RETRIES
) -> RecoveryAgentState:
    """Convenience wrapper mirroring Milestone 33's `run()` call shape."""
    result = graph.invoke({"user_message": user_message, "max_retries": max_retries})
    return result  # type: ignore[return-value]
