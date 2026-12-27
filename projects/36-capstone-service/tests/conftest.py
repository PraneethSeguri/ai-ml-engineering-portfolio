"""Milestone 47 -- `conftest.py` fixtures for spinning up the capstone
skeleton graph in tests, per the Milestone 46 design doc's build plan
("`conftest.py` fixtures for spinning up the graph in tests"). Every test
module in this project imports from `capstone_access`/`capstone_graph`/
`routing` directly (this repo's standing convention, see
`projects/34-phase3-langgraph-capstone/tests/test_capstone_graph.py`), so
this file's only job is the one `sys.path` insert every test file in this
project would otherwise have to repeat, plus the two small, genuinely
shared fixtures (a fresh `Tracer`/`CapstoneGraphDeps` pair and a compiled
graph built from it) that `test_capstone_graph.py` uses more than once.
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
    return CapstoneGraphDeps(tracer=tracer)


@pytest.fixture
def compiled_graph(deps: CapstoneGraphDeps):
    return build_capstone_graph(deps)
