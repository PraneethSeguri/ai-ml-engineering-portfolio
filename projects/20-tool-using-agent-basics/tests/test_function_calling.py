"""Tests for the function-calling planner: both halves of its real job --
(1) deciding whether a tool call is needed at all, and (2) when it is,
extracting a real structured `{name, arguments}` call from the message."""
from __future__ import annotations

from function_calling import DirectReply, FunctionCall, FunctionCallPlanner
from tools import RagQueryTool

_KNOWN_TOPICS = frozenset(
    {"overfitting", "embeddings", "retrieval", "augmented", "generation", "rag", "chunk"}
)


def _planner() -> FunctionCallPlanner:
    return FunctionCallPlanner(tool_spec=RagQueryTool.spec, known_topic_keywords=_KNOWN_TOPICS)


class TestRoutingDecision:
    def test_in_domain_question_with_question_mark_routes_to_tool(self) -> None:
        plan = _planner().plan("What is overfitting?")
        assert isinstance(plan, FunctionCall)
        assert plan.name == "query_knowledge_base"

    def test_in_domain_question_opening_with_wh_word_routes_to_tool(self) -> None:
        plan = _planner().plan("How does retrieval augmented generation work")
        assert isinstance(plan, FunctionCall)

    def test_explain_phrasing_routes_to_tool(self) -> None:
        plan = _planner().plan("Explain embeddings to me")
        assert isinstance(plan, FunctionCall)

    def test_greeting_is_a_direct_reply_with_no_tool_call(self) -> None:
        plan = _planner().plan("hello there")
        assert isinstance(plan, DirectReply)
        assert "ask me anything" in plan.text.lower()

    def test_thanks_is_a_direct_reply(self) -> None:
        plan = _planner().plan("thanks!")
        assert isinstance(plan, DirectReply)

    def test_blank_message_is_a_direct_reply(self) -> None:
        plan = _planner().plan("   ")
        assert isinstance(plan, DirectReply)
        assert "didn't receive" in plan.text.lower()

    def test_question_with_no_known_topic_mentioned_is_a_direct_reply(self) -> None:
        # A real question, but not one this single tool's domain covers --
        # the agent should say so honestly instead of calling a tool it
        # has no reason to expect will help.
        plan = _planner().plan("What is the weather like in Tokyo today?")
        assert isinstance(plan, DirectReply)
        assert "doesn't look like something" in plan.text.lower()

    def test_statement_mentioning_a_topic_without_a_question_is_not_routed(self) -> None:
        # Mentioning a topic keyword alone isn't enough -- it must also look
        # like a question. ("I love rag." is not a question.)
        plan = _planner().plan("I really love rag music.")
        assert isinstance(plan, DirectReply)

    def test_singular_form_of_a_plural_corpus_keyword_still_routes_to_tool(self) -> None:
        # Regression test for a real gap Milestone 35's dedicated agent+RAG
        # routing tests found: the corpus derives the plural keyword
        # "embeddings" (from a document titled "Embeddings"), but a real
        # user question singular-izes it ("What is a text embedding?").
        # Before the `_singular_variant` fix in `function_calling.py`, the
        # plain substring check `"embeddings" in lowered` missed this
        # entirely and silently sent the question to `DirectReply` instead
        # of the real RAG tool.
        plan = _planner().plan("What is a text embedding and what does it represent?")
        assert isinstance(plan, FunctionCall)
        assert plan.name == "query_knowledge_base"


class TestArgumentExtraction:
    def test_plain_question_extracts_question_only(self) -> None:
        plan = _planner().plan("What is overfitting?")
        assert isinstance(plan, FunctionCall)
        assert plan.arguments == {"question": "What is overfitting?"}

    def test_top_n_sources_phrasing_extracts_n_results(self) -> None:
        plan = _planner().plan("What is RAG? Give me the top 5 sources.")
        assert isinstance(plan, FunctionCall)
        assert plan.arguments["n_results"] == 5
        assert "top 5 sources" not in plan.arguments["question"].lower()

    def test_using_n_results_phrasing_extracts_n_results(self) -> None:
        plan = _planner().plan("Using 2 results, what is overfitting?")
        assert isinstance(plan, FunctionCall)
        assert plan.arguments["n_results"] == 2

    def test_bare_n_sources_phrasing_extracts_n_results(self) -> None:
        plan = _planner().plan("What is embeddings, 3 sources please?")
        assert isinstance(plan, FunctionCall)
        assert plan.arguments["n_results"] == 3

    def test_no_n_results_phrasing_omits_the_argument(self) -> None:
        plan = _planner().plan("What is chunk overlap?")
        assert isinstance(plan, FunctionCall)
        assert "n_results" not in plan.arguments

    def test_out_of_range_n_results_is_still_extracted_not_silently_dropped(self) -> None:
        # Extraction is not validation -- an out-of-schema value must still
        # surface as a real argument, so the tool's own ToolSpec.validate_
        # arguments (not this planner) is the single enforcement point,
        # exactly as a real LLM's raw (unvalidated) tool-call JSON would.
        plan = _planner().plan("Using 20 results, what is RAG?")
        assert isinstance(plan, FunctionCall)
        assert plan.arguments["n_results"] == 20

    def test_function_call_to_dict_shape(self) -> None:
        plan = _planner().plan("What is RAG?")
        assert isinstance(plan, FunctionCall)
        d = plan.to_dict()
        assert d == {"name": "query_knowledge_base", "arguments": {"question": "What is RAG?"}}

    def test_known_cosmetic_limitation_stray_punctuation_after_phrase_removal(self) -> None:
        # Documented, not hidden (see this project's README "Known
        # limitations"): removing a mid-sentence n_results phrase leaves
        # whatever punctuation surrounded it (a comma here) -- the regex
        # strips the matched phrase, not the sentence structure around it.
        # This doesn't affect correctness (the real RAG API still answers
        # the question fine with the stray comma present, proven in
        # test_agent.py's real end-to-end tests) but it's an honest, real
        # rough edge of a regex-based extractor rather than a true NLU
        # system, and it's pinned here so a future change either fixes it
        # on purpose or this test is updated on purpose -- not silently.
        plan = _planner().plan("What is embeddings, using 2 sources?")
        assert isinstance(plan, FunctionCall)
        assert plan.arguments["question"] == "What is embeddings, ?"
        assert plan.arguments["n_results"] == 2
