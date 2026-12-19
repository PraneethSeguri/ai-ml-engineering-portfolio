from __future__ import annotations

import pytest
from multi_tool_planner import MultiToolPlanner, _find_arithmetic_expression
from tool_access import DirectReply, FunctionCall, ToolParameter, ToolSpec

CALC_SPEC = ToolSpec(
    name="calculate",
    description="evaluates arithmetic",
    parameters=(ToolParameter(name="expression", type="string", required=True),),
)
RAG_SPEC = ToolSpec(
    name="query_knowledge_base",
    description="answers ML questions",
    parameters=(
        ToolParameter(name="question", type="string", required=True),
        ToolParameter(
            name="n_results", type="integer", required=False, minimum=1, maximum=10
        ),
    ),
)
TOPIC_KEYWORDS = frozenset({"overfitting", "embeddings", "retrieval", "rag", "chunking"})


@pytest.fixture
def planner() -> MultiToolPlanner:
    return MultiToolPlanner(
        tool_specs={"calculate": CALC_SPEC, "query_knowledge_base": RAG_SPEC},
        known_topic_keywords=TOPIC_KEYWORDS,
    )


# --- constructor validation --------------------------------------------------


def test_requires_both_known_tool_specs() -> None:
    with pytest.raises(ValueError, match="requires tool spec"):
        MultiToolPlanner(tool_specs={"calculate": CALC_SPEC}, known_topic_keywords=TOPIC_KEYWORDS)


# --- _find_arithmetic_expression: the real extraction logic -----------------


@pytest.mark.parametrize(
    "message,expected",
    [
        ("What is 12 * 4?", "12 * 4"),
        ("Compute 5 + 3", "5 + 3"),
        ("(3 + 4) * 2", "(3 + 4) * 2"),
        ("2+2", "2+2"),
        ("What's 100 / 4 please?", "100 / 4"),
    ],
)
def test_find_arithmetic_expression_extracts_real_candidates(
    message: str, expected: str
) -> None:
    assert _find_arithmetic_expression(message) == expected


@pytest.mark.parametrize(
    "message",
    [
        "What is retrieval-augmented generation?",
        "Using 2 results, what is chunking?",  # a bare digit, no operator
        "hi there!",
        "thanks, that's helpful",
        "What's the weather like in Tokyo today?",
    ],
)
def test_find_arithmetic_expression_returns_none_for_non_math_messages(message: str) -> None:
    assert _find_arithmetic_expression(message) is None


def test_find_arithmetic_expression_known_limitation_english_words_break_the_match() -> None:
    # Documented limitation (see multi_tool_planner.py's module docstring):
    # a word splitting two numbers prevents extraction, even though a human
    # would clearly read this as arithmetic.
    assert _find_arithmetic_expression("what is 3 plus 4") is None
    assert _find_arithmetic_expression("10% of 50") is None


# --- MultiToolPlanner.plan: routing decisions --------------------------------


def test_routes_pure_arithmetic_to_calculator(planner: MultiToolPlanner) -> None:
    plan = planner.plan("What is 12 * 4?")
    assert isinstance(plan, FunctionCall)
    assert plan.name == "calculate"
    assert plan.arguments == {"expression": "12 * 4"}


def test_routes_imperative_arithmetic_with_no_question_mark(planner: MultiToolPlanner) -> None:
    plan = planner.plan("Compute 5 + 3")
    assert isinstance(plan, FunctionCall)
    assert plan.name == "calculate"


def test_routes_ml_topic_question_to_rag_tool(planner: MultiToolPlanner) -> None:
    plan = planner.plan("What is retrieval-augmented generation?")
    assert isinstance(plan, FunctionCall)
    assert plan.name == "query_knowledge_base"
    assert plan.arguments == {"question": "What is retrieval-augmented generation?"}


def test_routes_ml_topic_question_with_n_results_to_rag_tool(planner: MultiToolPlanner) -> None:
    plan = planner.plan("What is chunking, using 2 sources?")
    assert isinstance(plan, FunctionCall)
    assert plan.name == "query_knowledge_base"
    assert plan.arguments["n_results"] == 2


def test_message_with_both_a_math_expression_and_a_topic_keyword_prefers_calculator(
    planner: MultiToolPlanner,
) -> None:
    # "overfitting" is a known ML topic keyword AND "2 + 2" is valid
    # arithmetic -- the documented, tested priority rule (see
    # multi_tool_planner.py's module docstring) says arithmetic wins.
    plan = planner.plan("overfitting is interesting, what is 2 + 2?")
    assert isinstance(plan, FunctionCall)
    assert plan.name == "calculate"
    assert plan.arguments["expression"] == "2 + 2"


def test_off_topic_question_with_no_math_gets_a_direct_decline(planner: MultiToolPlanner) -> None:
    plan = planner.plan("What's the weather like in Tokyo today?")
    assert isinstance(plan, DirectReply)
    assert "doesn't look like something either" in plan.text


def test_greeting_gets_a_direct_reply_no_tool_call(planner: MultiToolPlanner) -> None:
    plan = planner.plan("hi there!")
    assert isinstance(plan, DirectReply)


def test_blank_message_gets_a_direct_reply(planner: MultiToolPlanner) -> None:
    plan = planner.plan("   ")
    assert isinstance(plan, DirectReply)
    assert "didn't receive" in plan.text


def test_bare_digit_mention_without_operator_does_not_trigger_calculator(
    planner: MultiToolPlanner,
) -> None:
    # Regression guard: "2" alone (an n_results-style mention) must not be
    # misrouted to the calculator tool just because it contains a digit.
    plan = planner.plan("Using 20 results, what is chunking?")
    assert isinstance(plan, FunctionCall)
    assert plan.name == "query_knowledge_base"
