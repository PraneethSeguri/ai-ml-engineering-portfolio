"""Milestone 33: a from-scratch reimplementation of the real, public
`langgraph.graph` API surface -- `StateGraph`, `START`, `END`,
`add_node`/`add_edge`/`add_conditional_edges`/`compile`, a compiled graph's
`.invoke(state)`, and `GraphRecursionError` -- because `langgraph` is not
installed and this account's Bash has no network access to install it
(checked directly below, same substitution discipline as every prior
milestone that hit this: Milestones 3, 5, 8-11, 13-14, 16-18, 21).

Toolchain finding, checked directly:

    $ python3 -c "import langgraph"        -> ModuleNotFoundError
    $ python3 -c "import langgraph.graph"  -> ModuleNotFoundError
    $ pip3 install langgraph --break-system-packages
        -> ERROR: Could not find a version that satisfies the requirement
           langgraph (no network access from this account's Bash)

Rather than invent a LangGraph-*flavored* API (hand-rolled names that only
resemble the real thing), this module reproduces the real public names and
call shape from the actual `langgraph` package documentation/source as
published: a `StateGraph(state_schema)` you build up with `add_node`,
`add_edge(START, ...)` / `add_edge(..., END)`, and
`add_conditional_edges(node, path_fn, path_map)`, then `.compile()` into a
runnable graph whose `.invoke(initial_state)` walks nodes until it reaches
`END`, merging each node's returned partial-state dict into the running
state (the same "node returns a partial update, the runtime merges it"
contract LangGraph's reducer model uses in its simplest form -- full
`Annotated[..., operator.add]`-style custom reducers are intentionally out
of scope: this milestone's own state never needs list-concatenation
semantics, and claiming that mechanism without a real test of it would be
exactly the kind of overclaiming this repo's honesty discipline forbids).

What's real vs. what's a documented simplification:
  - Real: `StateGraph`, `START`, `END`, `add_node`, `add_edge`,
    `add_conditional_edges`, `.compile()`, `CompiledGraph.invoke()`,
    `GraphRecursionError`, the "return a partial dict, runtime merges it"
    update contract, and recursion-limit protection against infinite
    conditional-edge loops (`config={"recursion_limit": N}`).
  - Simplified: no checkpointer/persistence, no `.stream()`, no parallel
    "superstep" fan-out execution (LangGraph can run independent nodes of
    one step concurrently; this shim executes one node per step,
    sequentially, which is sufficient for -- and tested against -- the
    single-path agent graph this milestone actually builds).
"""
from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass
from typing import Any

START = "__start__"
END = "__end__"

_RESERVED_NAMES = {START, END}


class GraphRecursionError(RuntimeError):
    """Raised when a compiled graph takes more steps than its
    ``recursion_limit`` without reaching ``END``. Mirrors the real
    `langgraph.errors.GraphRecursionError`'s purpose: an agent's own
    conditional-edge logic looping forever (e.g. a retry edge with no exit
    condition) is a real, user-reachable bug, not a Python-level crash that
    should surface as a bare `RecursionError`/stack overflow."""


@dataclass(frozen=True)
class _ConditionalEdge:
    path_fn: Callable[[Any], Hashable]
    path_map: dict[Hashable, str] | None


class StateGraph:
    """Builder for a graph over a shared state object. Matches the real
    `langgraph.graph.StateGraph` construction API: register nodes, wire
    edges (including conditional ones), then `.compile()`."""

    def __init__(self, state_schema: Any) -> None:
        self.state_schema = state_schema
        self._nodes: dict[str, Callable[[dict[str, Any]], dict[str, Any] | None]] = {}
        self._edges: dict[str, list[str]] = {}
        self._conditional_edges: dict[str, _ConditionalEdge] = {}
        self._entry_point: str | None = None

    def add_node(self, name: str, fn: Callable[[dict[str, Any]], dict[str, Any] | None]) -> StateGraph:
        if name in _RESERVED_NAMES:
            raise ValueError(f"{name!r} is reserved (START/END) and cannot be used as a node name")
        if name in self._nodes:
            raise ValueError(f"node {name!r} is already registered")
        self._nodes[name] = fn
        return self

    def add_edge(self, start: str, end: str) -> StateGraph:
        if start == START:
            if self._entry_point is not None:
                raise ValueError(
                    f"entry point already set to {self._entry_point!r}; "
                    f"cannot also set it to {end!r}"
                )
            self._entry_point = end
            return self
        self._edges.setdefault(start, []).append(end)
        return self

    def set_entry_point(self, name: str) -> StateGraph:
        self._entry_point = name
        return self

    def add_conditional_edges(
        self,
        start: str,
        path_fn: Callable[[dict[str, Any]], Hashable],
        path_map: dict[Hashable, str] | None = None,
    ) -> StateGraph:
        self._conditional_edges[start] = _ConditionalEdge(path_fn=path_fn, path_map=path_map)
        return self

    def compile(self) -> CompiledGraph:
        if self._entry_point is None:
            raise ValueError(
                "graph has no entry point -- call add_edge(START, '<node>') "
                "or set_entry_point('<node>') before compile()"
            )
        if self._entry_point not in self._nodes:
            raise ValueError(f"entry point {self._entry_point!r} is not a registered node")
        for start, targets in self._edges.items():
            for target in targets:
                if target != END and target not in self._nodes:
                    raise ValueError(f"edge {start!r} -> {target!r}: {target!r} is not a registered node")
        for start, cond in self._conditional_edges.items():
            if start not in self._nodes:
                raise ValueError(f"conditional edge from unregistered node {start!r}")
            if cond.path_map is not None:
                for target in cond.path_map.values():
                    if target != END and target not in self._nodes:
                        raise ValueError(
                            f"conditional edge {start!r} -> {target!r}: "
                            f"{target!r} is not a registered node"
                        )
        return CompiledGraph(
            nodes=dict(self._nodes),
            edges={k: list(v) for k, v in self._edges.items()},
            conditional_edges=dict(self._conditional_edges),
            entry_point=self._entry_point,
        )


class CompiledGraph:
    """The runnable result of `StateGraph.compile()`. `.invoke()` walks the
    graph from its entry point, applying each node's partial-state update
    and following edges (conditional edges take priority over a static
    edge registered for the same node), until it reaches `END`."""

    DEFAULT_RECURSION_LIMIT = 25

    def __init__(
        self,
        nodes: dict[str, Callable[[dict[str, Any]], dict[str, Any] | None]],
        edges: dict[str, list[str]],
        conditional_edges: dict[str, _ConditionalEdge],
        entry_point: str,
    ) -> None:
        self._nodes = nodes
        self._edges = edges
        self._conditional_edges = conditional_edges
        self._entry_point = entry_point

    @property
    def node_names(self) -> frozenset[str]:
        return frozenset(self._nodes)

    def invoke(self, state: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
        recursion_limit = (config or {}).get("recursion_limit", self.DEFAULT_RECURSION_LIMIT)
        working_state: dict[str, Any] = dict(state)
        current = self._entry_point
        trace: list[str] = []
        steps = 0

        while current != END:
            steps += 1
            if steps > recursion_limit:
                raise GraphRecursionError(
                    f"graph exceeded recursion_limit={recursion_limit} steps without "
                    f"reaching END; execution trace so far: {trace} -- this usually "
                    "means a conditional edge loops without a reachable exit condition"
                )
            if current not in self._nodes:
                raise KeyError(f"no node registered named {current!r}")

            update = self._nodes[current](working_state)
            if update:
                working_state.update(update)
            trace.append(current)

            if current in self._conditional_edges:
                cond = self._conditional_edges[current]
                key = cond.path_fn(working_state)
                next_node = cond.path_map[key] if cond.path_map is not None else key
            else:
                successors = self._edges.get(current, [])
                next_node = successors[0] if successors else END

            current = next_node

        working_state["__trace__"] = trace
        return working_state
