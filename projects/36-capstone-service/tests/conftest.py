"""Milestones 47-48 -- `conftest.py` fixtures for spinning up the capstone
graph in tests, per the Milestone 46 design doc's build plan
("`conftest.py` fixtures for spinning up the graph in tests"). Every test
module in this project imports from `capstone_access`/`capstone_graph`/
`routing` directly (this repo's standing convention, see
`projects/34-phase3-langgraph-capstone/tests/test_capstone_graph.py`), so
this file's only job is the one `sys.path` insert every test file in this
project would otherwise have to repeat, plus the small, genuinely shared
fixtures (a fresh `Tracer`/`CapstoneGraphDeps` pair and a compiled graph
built from it) that more than one test module uses.

Milestone 48 adds `deps`'s teardown: `CapstoneGraphDeps.rag_tool` now
holds a real `RegistryDrivenRagTool`, which cold-starts a real
`RagPipeline` per instance (per-test, since `deps` is function-scoped) --
`tool.close()` is called on teardown so each test's pipeline/connection is
released rather than accumulating across the whole test session, the same
resource-hygiene discipline `test_registry_rag_tool.py`'s own
`try/finally: tool.close()` blocks already follow in Milestone 34.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest  # noqa: E402
from capstone_access import Tracer  # noqa: E402
from capstone_graph import CapstoneGraphDeps, build_capstone_graph  # noqa: E402


@pytest.fixture
def tracer() -> Tracer:
    return Tracer()


@pytest.fixture
def deps(tracer: Tracer) -> CapstoneGraphDeps:
    graph_deps = CapstoneGraphDeps(tracer=tracer)
    yield graph_deps
    graph_deps.rag_tool.close()


@pytest.fixture
def compiled_graph(deps: CapstoneGraphDeps):
    return build_capstone_graph(deps)
