from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import pytest  # noqa: E402
from injection_access import CalculatorTool, RagPipeline, RagQueryTool  # noqa: E402


@pytest.fixture(scope="session")
def rag_query_tool() -> RagQueryTool:
    """Real, unmodified Milestone 31 `RagQueryTool`, built once for the
    whole test session -- it builds Milestone 25's real Flask RAG API (and
    thus Milestone 19's real RagPipeline) in its constructor, the same
    session-scoped cost discipline Milestone 41's own `conftest.py` uses."""
    return RagQueryTool()


@pytest.fixture(scope="session")
def calculator_tool() -> CalculatorTool:
    return CalculatorTool()


@pytest.fixture()
def fresh_rag_pipeline() -> RagPipeline:
    """A standalone, in-memory Milestone 19 `RagPipeline`, independent of
    `rag_query_tool`'s own internal pipeline instance, so tests that inject
    a malicious chunk directly into the vector store (indirect-injection
    tests) never mutate shared, session-scoped state other tests rely on."""
    return RagPipeline.build_default(db_path=":memory:")
