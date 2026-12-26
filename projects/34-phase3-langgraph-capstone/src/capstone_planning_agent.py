"""Milestone 45: `RegistryPlanningAgent` -- a thin `PlanningAgent` subclass
that decomposes a message with a Milestone 39 registry-resolved decomposer
(`versioned_components.build_decomposer`) instead of Milestone 36's
hardcoded `task_decomposer.decompose_into_subtasks`.

**Why a subclass instead of a constructor parameter.** Milestone 36's
`PlanningAgent.run()` calls the module-level `decompose_into_subtasks`
function directly (imported by name at the top of `planning_agent.py`), not
through any instance attribute -- there is no existing seam to inject a
different decompose function without either (a) monkeypatching the
imported name in Milestone 36's own module, which would silently change
behavior for every *other* `PlanningAgent` instance sharing that module
(including every one of Milestones 36-40's own tests, if they ran in the
same process), or (b) overriding `run()` in a subclass, which touches
nothing outside this one class. (b) is the only one of the two that is
actually safe, so that's what this does -- `run()`'s body below is
otherwise an exact, unchanged copy of Milestone 36's own implementation
(same `_subtask_outcome`/`synthesize_final_reply` calls, same single-
subtask pass-through contract), proven identical by
`tests/test_capstone_planning_agent.py::test_v1_decomposer_matches_stock_planning_agent`.

**What actually changes.** `build_decomposer(registry, version)` rebuilds
only Milestone 36's strategy-6 ("...and summarize...") regex from the
registry-resolved opener word list; strategies 1-5 are reused byte-for-byte
from the live `task_decomposer` module (see `versioned_components.py`'s own
docstring). Selecting `"v2"` here means this planning agent now splits
"What is RAG and summarize chunking" into two sub-tasks where Milestone
36's own stock agent (registered `"v1"` openers) would not --
`tests/test_capstone_planning_agent.py::test_v2_decomposer_splits_a_v1_miss`
proves this against the exact sentence Milestone 36's own module docstring
names as its documented limitation.
"""
from __future__ import annotations

from typing import Any

from capstone_access import (
    DECOMPOSER_OPENERS_COMPONENT,
    DEFAULT_MAX_RETRIES,
    ModelVersionRegistry,
    PlanningAgent,
    PlanningResult,
    _subtask_outcome,
    build_default_recovery_agent_graph,
    run_recovery_agent,
    synthesize_final_reply,
)
from registry_access import task_decomposer  # noqa: F401 -- see capstone_access re-export
from versioned_components import build_decomposer


class RegistryPlanningAgent(PlanningAgent):
    """A `PlanningAgent` whose decomposition strategy is resolved from a
    `ModelVersionRegistry` at construction time, instead of hardcoded."""

    def __init__(
        self,
        registry: ModelVersionRegistry,
        *,
        decomposer_version: str | None = None,
        graph: Any | None = None,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        super().__init__(graph=graph, max_retries=max_retries)
        self.registry = registry
        self._decompose = build_decomposer(registry, decomposer_version)
        self._resolved_decomposer_version = registry.resolve(
            DECOMPOSER_OPENERS_COMPONENT, decomposer_version
        ).version

    @property
    def resolved_decomposer_version(self) -> str:
        return self._resolved_decomposer_version

    def run(self, message: str) -> PlanningResult:
        subtasks = self._decompose(message)
        results = [
            _subtask_outcome(subtask, run_recovery_agent(self._graph, subtask, self._max_retries))
            for subtask in subtasks
        ]
        if len(results) == 1:
            final_reply = results[0].reply
        else:
            final_reply = synthesize_final_reply(results)
        return PlanningResult(
            original_message=message,
            subtasks=subtasks,
            subtask_results=results,
            final_reply=final_reply,
        )


def build_registry_planning_agent(
    registry: ModelVersionRegistry,
    tools: dict[str, Any],
    *,
    decomposer_version: str | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> RegistryPlanningAgent:
    """Factory mirroring every other `build_default_*`/`build_*` helper in
    this repo: wires `tools` into a fresh recovery graph, then wraps it in
    a `RegistryPlanningAgent` resolved against `registry`."""
    graph = build_default_recovery_agent_graph(tools, max_retries=max_retries)
    return RegistryPlanningAgent(
        registry, decomposer_version=decomposer_version, graph=graph, max_retries=max_retries
    )
