"""Cross-project import wiring, following the exact flat-module-name
``sys.path``-insert convention documented in `projects/07-vector-db-chunks/
src/index_pipeline.py` and reused unchanged by Milestones 19-27/31-40/43-44:
inserts the `src/` directories of the projects this one depends on onto
`sys.path` and re-exports the symbols this project's own modules/scripts/
tests need under one stable import surface.

Milestone 45 ("Phase 3 capstone: a documented, tested multi-tool LangGraph
agent service combining Milestones 31-44") does not rebuild the planner,
the tools, the LangGraph shim, the error-recovery graph, the task
decomposer, the conversational-memory layer, the tracing layer, the
model/prompt registry, or the injection defense -- it reuses every one of
those, completely unchanged, as the layers this project composes into one
explicit top-level graph:

  - Milestone 33's `langgraph_shim` (`StateGraph`/`START`/`END`/
    `GraphRecursionError`) -- this project's own `capstone_graph.py` builds
    a *second*, top-level graph with this exact same shim, one level above
    Milestone 34's subtask-level recovery graph (a graph of graphs, the
    same layering Milestone 36's `PlanningAgent` already uses when it calls
    `run_recovery_agent` once per decomposed subtask).
  - Milestone 37's `ConversationalAgent`/`ConversationMemory` (multi-turn
    "that"/"it" memory).
  - Milestone 38's `TracedTool`/`Tracer` (per-step structured tracing).
  - Milestone 39's `ModelVersionRegistry`/`build_default_registry` plus
    `build_answer_generator`/`build_decomposer` (registry-resolved,
    versioned RAG-answer-generator and task-decomposer configuration).
  - Milestone 43's `SanitizingTool`/`injection_detector`/`output_scanner`
    (direct and indirect prompt-injection defense).

What's genuinely new in this project (`src/security_guarded_tool.py`,
`src/registry_rag_tool.py`, `src/capstone_planning_agent.py`,
`src/capstone_graph.py`, `src/capstone_agent.py`, `src/capstone_api.py`)
is: (1) a thin, `ToolResult`-contract-preserving adapter around Milestone
43's `SanitizingTool` so a security-guarded tool can be dropped straight
into Milestone 34's unchanged recovery graph; (2) a RAG tool built
directly from Milestone 9's `RagPipeline.build_default()` using a
registry-resolved `answer_generator` config (rather than Milestone 20's
fixed-config `RagQueryTool`), with Milestone 43's indirect-injection output
scan applied before the answer ever leaves the tool; (3) a thin
`PlanningAgent` subclass that decomposes with a registry-resolved
decomposer instead of Milestone 36's hardcoded opener list; (4) the new
top-level graph and session-based API that wire all of the above together
and expose it over HTTP, the same "wrap the agent in a graph, serve the
graph behind a hardened Flask API" shape Milestones 33/40 already
established separately -- this milestone is the first to do both at once,
for the *whole* Phase 3 stack.
"""
from __future__ import annotations

import sys
from pathlib import Path

_THIS_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_PORTFOLIO_ROOT = _THIS_PROJECT_ROOT.parent
_M01_ROOT = _PORTFOLIO_ROOT / "01-classical-ml-pipeline"
_M09_ROOT = _PORTFOLIO_ROOT / "09-rag-pipeline"
_M20_ROOT = _PORTFOLIO_ROOT / "20-tool-using-agent-basics"
_M21_ROOT = _PORTFOLIO_ROOT / "21-multi-tool-agent"
_M22_ROOT = _PORTFOLIO_ROOT / "22-langgraph-agent"
_M23_ROOT = _PORTFOLIO_ROOT / "23-agent-error-recovery"
_M25_ROOT = _PORTFOLIO_ROOT / "25-planning-agent"
_M26_ROOT = _PORTFOLIO_ROOT / "26-agent-memory"
_M27_ROOT = _PORTFOLIO_ROOT / "27-agent-observability"
_M28_ROOT = _PORTFOLIO_ROOT / "28-model-prompt-registry"
_M32_ROOT = _PORTFOLIO_ROOT / "32-agent-prompt-injection-defense"

for _p in (
    _M01_ROOT,  # so `from service.middleware import ...` resolves
    _M09_ROOT / "src",
    _M20_ROOT / "src",
    _M21_ROOT / "src",
    _M22_ROOT / "src",
    _M23_ROOT / "src",
    _M25_ROOT / "src",
    _M26_ROOT / "src",
    _M27_ROOT / "src",
    _M28_ROOT / "src",
    _M32_ROOT / "src",
):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from calculator_tool import CalculatorTool  # noqa: E402
from component_versions import build_default_registry  # noqa: E402
from conversation_memory import ConversationMemory, ConversationTurn  # noqa: E402
from conversational_agent import ConversationalAgent  # noqa: E402
from injection_detector import (  # noqa: E402
    InjectionCategory,
    InjectionScanResult,
    RiskLevel,
    classify_score,
    redact_matches,
    scan_text,
)
from langgraph_shim import END, START, CompiledGraph, GraphRecursionError, StateGraph  # noqa: E402
from multi_tool_planner import FunctionCall, MultiToolPlanner  # noqa: E402
from output_scanner import (  # noqa: E402
    OutputScanResult,
    sanitize_rag_answer,
    scan_rag_answer,
)
from pipeline import RagAnswer, RagPipeline  # noqa: E402
from planning_agent import (  # noqa: E402
    DEFAULT_MAX_RETRIES,
    PlanningAgent,
    PlanningResult,
    SubtaskResult,
    _subtask_outcome,
    synthesize_final_reply,
)
from recovery_access import derive_topic_keywords  # noqa: E402
from recovery_graph import (  # noqa: E402
    DEFAULT_TIMEOUT_SECONDS,
    build_default_recovery_agent_graph,
)
from recovery_graph import run as run_recovery_agent  # noqa: E402
from registry import ModelVersionRegistry  # noqa: E402
from registry_access import ExtractiveAnswerGenerator  # noqa: E402
from sanitizing_tool import GuardedToolResult, SanitizingAction, SanitizingTool  # noqa: E402
from service.logging_config import configure_logging, monotonic_ms, new_request_id  # noqa: E402
from service.middleware import RateLimiter, RateLimitExceededError  # noqa: E402
from tools import (  # noqa: E402
    RagQueryTool,
    ToolArgumentError,
    ToolExecutionError,
    ToolParameter,
    ToolResult,
    ToolSpec,
)
from traced_tool import TracedTool  # noqa: E402
from tracer import TraceEvent, Tracer  # noqa: E402
from versioned_components import (  # noqa: E402
    ANSWER_GENERATOR_COMPONENT,
    DECOMPOSER_OPENERS_COMPONENT,
    build_answer_generator,
    build_decomposer,
)

try:  # DirectReply lives in multi_tool_planner.py in some Milestone 32 layouts
    from multi_tool_planner import DirectReply  # noqa: E402
except ImportError:  # pragma: no cover - defensive, matches recovery_access's own posture
    from recovery_graph import DirectReply  # type: ignore  # noqa: E402

__all__ = [
    "ANSWER_GENERATOR_COMPONENT",
    "DECOMPOSER_OPENERS_COMPONENT",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_TIMEOUT_SECONDS",
    "END",
    "START",
    "CalculatorTool",
    "CompiledGraph",
    "GraphRecursionError",
    "StateGraph",
    "ConversationMemory",
    "ConversationTurn",
    "ConversationalAgent",
    "DirectReply",
    "ExtractiveAnswerGenerator",
    "FunctionCall",
    "GuardedToolResult",
    "InjectionCategory",
    "InjectionScanResult",
    "ModelVersionRegistry",
    "MultiToolPlanner",
    "OutputScanResult",
    "PlanningAgent",
    "PlanningResult",
    "RagAnswer",
    "RagPipeline",
    "RagQueryTool",
    "RateLimitExceededError",
    "RateLimiter",
    "RiskLevel",
    "SanitizingAction",
    "SanitizingTool",
    "SubtaskResult",
    "ToolArgumentError",
    "ToolExecutionError",
    "ToolParameter",
    "ToolResult",
    "ToolSpec",
    "TraceEvent",
    "Tracer",
    "TracedTool",
    "_subtask_outcome",
    "build_answer_generator",
    "build_decomposer",
    "build_default_recovery_agent_graph",
    "build_default_registry",
    "classify_score",
    "configure_logging",
    "derive_topic_keywords",
    "monotonic_ms",
    "new_request_id",
    "redact_matches",
    "run_recovery_agent",
    "sanitize_rag_answer",
    "scan_rag_answer",
    "scan_text",
    "synthesize_final_reply",
]
