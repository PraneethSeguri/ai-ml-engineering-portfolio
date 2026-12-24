from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import pytest  # noqa: E402
from agent_event_access import CalculatorTool, MultiToolPlanner, RagQueryTool  # noqa: E402


@pytest.fixture(scope="session")
def shared_tools():
    """Real `CalculatorTool`/`RagQueryTool`, built once for the whole test
    session -- the exact same `scope="module"`-style cost discipline
    Milestone 40's own `tests/test_session_store.py` uses, because
    `RagQueryTool` builds Milestone 25's real RAG pipeline in its
    constructor."""
    return {
        MultiToolPlanner.CALCULATE_TOOL_NAME: CalculatorTool(),
        MultiToolPlanner.RAG_TOOL_NAME: RagQueryTool(),
    }
