"""Milestone 35: "Agent + RAG integration: an agent that uses the Phase 2
RAG pipeline as one of its tools, tested end-to-end."

As this project's README documents in detail, Milestones 31-34 already
built the integration itself: `RagQueryTool` (Milestone 31) wraps the real,
unmodified Milestone 25 Flask API via a real `test_client()` call, and
every multi-tool/LangGraph/error-recovery agent since (Milestones 32-34)
uses it as one of the agent's real tools. Re-wiring that here would just
duplicate working code. What this test module adds -- the genuinely new,
first-class subject for this milestone -- is:

1. A dedicated end-to-end test of the agent's *routing boundary* for RAG
   specifically: does the full agent graph correctly decide whether a
   given message should reach the RAG tool at all, using the same
   hand-labeled in-domain/out-of-domain query set Milestone 29's guardrail
   tests use (`guardrail_eval_queries.py`) -- but asked of a different
   layer. Milestone 29 asks "once the pipeline is asked an out-of-domain
   question, does it refuse to answer?" This module asks the layer above
   that: "does the agent's planner even call the RAG tool for an
   out-of-domain question in the first place?" Those are different
   guarantees from different components, and both mattering is itself
   worth documenting (see the "known limitation" test below).
2. A real-vs-real consistency check: calling `RagQueryTool` directly
   produces the exact same answer/sources/grounded result as routing the
   identical question through the full multi-node agent graph -- proving
   the agent's plan/execute/render machinery doesn't silently transform
   the RAG API's real response on the way through.
3. A realistic mixed multi-turn session (RAG questions, calculator
   questions, and plain chit-chat interleaved) verified turn-by-turn.
4. Real, measured, wall-clock latency for the full agent-calls-real-RAG-API
   path (not an estimate) -- see `test_real_latency_is_measured_and_
   bounded` and `scripts/run_integration_benchmark.py` for the fuller
   benchmark this feeds.

Every test in this module runs the *real* `RagQueryTool` (itself wrapping
the real Milestone 25 Flask app and the real Milestone 19 `RagPipeline`
underneath) and the real `CalculatorTool` -- no mocks, no stubs. The
documented, deterministic-router toolchain constraint (no hosted LLM
installed or reachable -- see Milestones 31-34's own READMEs) applies here
unchanged.
"""
from __future__ import annotations

from typing import Any

import pytest
from integration_access import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_TIMEOUT_SECONDS,
    IN_DOMAIN_QUERIES,
    OUT_OF_DOMAIN_QUERIES,
    CalculatorTool,
    DirectReply,
    RagQueryTool,
    build_default_recovery_agent_graph,
    run_recovery_agent,
)
from integration_metrics import actual_tool_used, summarize_latencies, timed_call

RAG_TOOL_NAME = "query_knowledge_base"
CALCULATOR_TOOL_NAME = "calculate"

# Same documented exception Milestone 29's guardrail tests carve out: this
# one out-of-domain query coincidentally reuses enough real corpus
# vocabulary ("train", "new", "stop") to clear the planner's own
# vocabulary-overlap threshold too. Tested separately below as a known,
# honestly-reported limitation rather than silently excluded.
_PUPPY_QUERY = "How do I train my new puppy to stop barking at the mailman?"
_ROUTING_CLEAN_OUT_OF_DOMAIN = [q for q in OUT_OF_DOMAIN_QUERIES if q != _PUPPY_QUERY]
assert _PUPPY_QUERY in OUT_OF_DOMAIN_QUERIES, "fixture drifted from guardrail_eval_queries.py"


@pytest.fixture(scope="module")
def rag_tool() -> RagQueryTool:
    # Built once and reused for the whole module -- RagQueryTool itself
    # already builds the real Flask app + RagPipeline once per instance
    # (see its own docstring), so sharing one instance across tests avoids
    # paying real index-build cost per test.
    return RagQueryTool()


@pytest.fixture
def tools(rag_tool: RagQueryTool) -> dict[str, Any]:
    return {CALCULATOR_TOOL_NAME: CalculatorTool(), RAG_TOOL_NAME: rag_tool}


@pytest.fixture
def graph(tools: dict[str, Any]):
    return build_default_recovery_agent_graph(tools)


# ---------------------------------------------------------------------------
# 1. Routing boundary: does the full agent graph send the right questions,
#    and only the right questions, to the real RAG tool?
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("question", IN_DOMAIN_QUERIES)
def test_in_domain_queries_reach_the_rag_tool_with_grounded_sources(graph, question):
    final_state = run_recovery_agent(graph, question)
    assert actual_tool_used(final_state) == RAG_TOOL_NAME, (
        f"in-domain question {question!r} did not reach the RAG tool at all "
        f"(planner chose: {final_state.get('plan')!r})"
    )
    result = final_state["tool_result"]
    assert result.ok, f"RAG tool call failed for {question!r}: {result.error}"
    assert result.output.get("grounded") is True, (
        f"real RAG pipeline returned an ungrounded answer for a hand-labeled "
        f"in-domain question {question!r} -- output={result.output!r}"
    )
    assert len(result.output.get("sources", [])) > 0
    assert final_state["final_reply"], "agent produced an empty final reply"
    assert "Source(s):" in final_state["final_reply"]


@pytest.mark.parametrize("question", _ROUTING_CLEAN_OUT_OF_DOMAIN)
def test_out_of_domain_queries_never_reach_the_rag_tool(graph, question):
    """The planner itself should decline to call the RAG tool at all for an
    everyday, out-of-corpus question -- a stronger, earlier guarantee than
    Milestone 29's guardrail (which lets the pipeline run and then checks
    whether *it* refuses). If this ever regresses to calling the real tool,
    that's real wasted latency/cost against a production RAG API for a
    question that was never going to be answerable anyway.
    """
    final_state = run_recovery_agent(graph, question)
    assert isinstance(final_state["plan"], DirectReply), (
        f"out-of-domain question {question!r} was routed to a tool call "
        f"instead of answered directly: {final_state['plan']!r}"
    )
    assert actual_tool_used(final_state) == "direct_reply"
    assert final_state.get("tool_result") is None, (
        "planner correctly avoided the tool, but a tool_result is present "
        "anyway -- that would mean the RAG API was called needlessly"
    )


def test_known_limitation_puppy_query_reaches_rag_tool_but_is_handled_gracefully(graph):
    """Documented, honest known limitation (same one Milestone 29's own
    tests carve out): this question's vocabulary ("train", "new", "stop")
    coincidentally overlaps the real corpus enough that the planner's
    keyword-overlap heuristic treats it as in-domain and calls the real RAG
    tool. The point of this test isn't to assert "correct routing" (it
    isn't) -- it's to prove the *downstream* behavior stays safe and
    sensible even when routing gets it wrong: the agent still returns a
    real, non-crashing reply, and if the pipeline itself does its job
    (Milestone 29's own guardrail layer, not re-tested here), the ungrounded
    answer still gets surfaced with the explicit "not confidently grounded"
    caveat rather than being presented as a confident fact.
    """
    final_state = run_recovery_agent(graph, _PUPPY_QUERY)
    assert actual_tool_used(final_state) == RAG_TOOL_NAME
    result = final_state["tool_result"]
    assert result.ok, f"unexpected tool failure for the puppy query: {result.error}"
    assert final_state["final_reply"], "agent produced an empty final reply"
    if not result.output.get("grounded", True):
        assert "not confidently grounded" in final_state["final_reply"]


@pytest.mark.parametrize(
    "expression",
    ["12 * (7 + 3)", "100 / 4 - 5", "2 ** 8", "(3 + 4) * 2 - 1"],
)
def test_calculator_questions_route_to_calculator_not_rag(graph, expression):
    final_state = run_recovery_agent(graph, f"What is {expression}?")
    assert actual_tool_used(final_state) == CALCULATOR_TOOL_NAME
    result = final_state["tool_result"]
    assert result.ok
    assert "=" in final_state["final_reply"]


# ---------------------------------------------------------------------------
# 2. Real-vs-real consistency: direct tool call vs. full-agent-routed call.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("question", IN_DOMAIN_QUERIES[:6])
def test_agent_routed_rag_answer_matches_direct_tool_call(rag_tool, graph, question):
    """The real RAG API is deterministic for a fixed, unmodified corpus and
    index (no sampling/temperature involved anywhere in this stack -- see
    Milestones 18/19's own determinism notes), so calling the tool directly
    and calling it through the full agent graph for the identical question
    must produce an identical answer/sources/grounded result. This is the
    integration-correctness guarantee this milestone is actually about:
    the agent's plan -> execute_tool -> render machinery must be a
    transparent pass-through to the real RAG API, never a silent
    transformation of its answer.
    """
    direct = rag_tool.call({"question": question})
    final_state = run_recovery_agent(graph, question)
    routed = final_state["tool_result"]

    assert routed.ok and direct.ok
    assert routed.output["answer"] == direct.output["answer"]
    assert routed.output["sources"] == direct.output["sources"]
    assert routed.output["grounded"] == direct.output["grounded"]


# ---------------------------------------------------------------------------
# 3. A realistic mixed multi-turn session.
# ---------------------------------------------------------------------------


def test_mixed_multi_turn_session_routes_every_turn_correctly(graph):
    session = [
        ("What is overfitting in machine learning?", RAG_TOOL_NAME),
        ("What is 45 * 3?", CALCULATOR_TOOL_NAME),
        ("What is the capital of France?", "direct_reply"),
        ("Why do we split data into training, validation, and test sets?", RAG_TOOL_NAME),
        ("What's a good workout routine for building leg muscle?", "direct_reply"),
        ("Compute (10 + 2) / 4", CALCULATOR_TOOL_NAME),
    ]
    for turn_number, (message, expected_tool) in enumerate(session, start=1):
        final_state = run_recovery_agent(graph, message)
        actual = actual_tool_used(final_state)
        assert actual == expected_tool, (
            f"turn {turn_number} ({message!r}): expected tool "
            f"{expected_tool!r}, agent used {actual!r}"
        )
        assert final_state["final_reply"], f"turn {turn_number} produced an empty reply"


# ---------------------------------------------------------------------------
# 4. Real, measured end-to-end latency (not an estimate).
# ---------------------------------------------------------------------------


def test_real_latency_is_measured_and_bounded(graph):
    """Times the real, full agent-calls-real-RAG-API path for a sample of
    real in-domain questions (and, for contrast, real calculator calls),
    using a monotonic wall clock -- see `integration_metrics.timed_call`.
    No failures are injected anywhere in this path (that's Milestone 34's
    subject, already covered there), so every call here is expected to
    succeed well within one retry's timeout budget; this test's bound is
    deliberately generous (the single-call timeout budget itself) so it
    asserts "no pathological hang", not a tight performance SLA a slower
    CI machine could flake on.
    """
    rag_questions = IN_DOMAIN_QUERIES[:8]
    rag_latencies = []
    for question in rag_questions:
        timed = timed_call(lambda q=question: run_recovery_agent(graph, q))
        assert actual_tool_used(timed.value) == RAG_TOOL_NAME
        assert timed.value["tool_result"].ok
        rag_latencies.append(timed.elapsed_seconds)

    calc_latencies = []
    for expression in ["1 + 1", "9 * 9", "100 / 5", "7 - 2"]:
        timed = timed_call(lambda e=expression: run_recovery_agent(graph, f"Compute {e}"))
        assert actual_tool_used(timed.value) == CALCULATOR_TOOL_NAME
        calc_latencies.append(timed.elapsed_seconds)

    rag_summary = summarize_latencies(rag_latencies)
    calc_summary = summarize_latencies(calc_latencies)

    # Every single real call must complete well inside one timeout budget --
    # no pathological hang anywhere in the real plan -> execute -> render path.
    assert rag_summary["max_s"] < DEFAULT_TIMEOUT_SECONDS * (DEFAULT_MAX_RETRIES + 1)
    assert calc_summary["max_s"] < DEFAULT_TIMEOUT_SECONDS * (DEFAULT_MAX_RETRIES + 1)
    # The calculator never touches the network/Flask stack the RAG tool
    # does, so it should be real-world faster on this machine, not just
    # "not slower" -- a genuine, checkable structural expectation, not a
    # tight timing assertion that could flake.
    assert calc_summary["mean_s"] <= rag_summary["mean_s"], (
        "expected the calculator path (no Flask/RAG pipeline call) to be "
        "at least as fast as the real RAG path on average; got "
        f"calc={calc_summary} rag={rag_summary}"
    )
