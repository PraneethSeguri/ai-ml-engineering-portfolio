"""Tests for `ToolParameter`/`ToolSpec` validation and `RagQueryTool`'s real
end-to-end call through the real, unmodified Milestone 25 Flask API."""
from __future__ import annotations

import pytest
from tools import RagQueryTool, ToolArgumentError, ToolParameter, ToolSpec


class TestToolParameter:
    def test_valid_string_passes(self) -> None:
        p = ToolParameter(name="question", type="string", required=True)
        assert p.validate("What is RAG?") == "What is RAG?"

    def test_blank_string_rejected(self) -> None:
        p = ToolParameter(name="question", type="string", required=True)
        with pytest.raises(ToolArgumentError, match="must not be blank"):
            p.validate("   ")

    def test_wrong_type_rejected(self) -> None:
        p = ToolParameter(name="question", type="string", required=True)
        with pytest.raises(ToolArgumentError, match="must be a string"):
            p.validate(42)

    def test_bool_rejected_for_integer_parameter(self) -> None:
        # The real Python gotcha Milestone 22's schema.py already guards
        # against in the opposite direction: bool is an int subclass, so a
        # naive isinstance(value, int) check would silently accept True/False
        # as a valid integer argument.
        p = ToolParameter(name="n_results", type="integer", required=False)
        with pytest.raises(ToolArgumentError, match="must be a integer, got bool"):
            p.validate(True)

    def test_integer_below_minimum_rejected(self) -> None:
        p = ToolParameter(name="n_results", type="integer", required=False, minimum=1, maximum=10)
        with pytest.raises(ToolArgumentError, match=">= 1"):
            p.validate(0)

    def test_integer_above_maximum_rejected(self) -> None:
        p = ToolParameter(name="n_results", type="integer", required=False, minimum=1, maximum=10)
        with pytest.raises(ToolArgumentError, match="<= 10"):
            p.validate(11)

    def test_integer_within_range_passes(self) -> None:
        p = ToolParameter(name="n_results", type="integer", required=False, minimum=1, maximum=10)
        assert p.validate(5) == 5


class TestToolSpecValidateArguments:
    def setup_method(self) -> None:
        self.spec = ToolSpec(
            name="query_knowledge_base",
            description="test",
            parameters=(
                ToolParameter(name="question", type="string", required=True),
                ToolParameter(
                    name="n_results", type="integer", required=False, minimum=1, maximum=10
                ),
            ),
        )

    def test_missing_required_argument_rejected(self) -> None:
        with pytest.raises(ToolArgumentError, match="missing required"):
            self.spec.validate_arguments({})

    def test_unknown_argument_rejected(self) -> None:
        with pytest.raises(ToolArgumentError, match="unknown argument"):
            self.spec.validate_arguments({"question": "What is RAG?", "bogus": 1})

    def test_optional_argument_may_be_omitted(self) -> None:
        validated = self.spec.validate_arguments({"question": "What is RAG?"})
        assert validated == {"question": "What is RAG?"}

    def test_valid_arguments_pass_through(self) -> None:
        validated = self.spec.validate_arguments({"question": "What is RAG?", "n_results": 3})
        assert validated == {"question": "What is RAG?", "n_results": 3}

    def test_to_schema_shape(self) -> None:
        schema = self.spec.to_schema()
        assert schema["name"] == "query_knowledge_base"
        assert schema["parameters"]["required"] == ["question"]
        assert "n_results" in schema["parameters"]["properties"]
        assert schema["parameters"]["properties"]["n_results"]["minimum"] == 1


@pytest.fixture(scope="module")
def rag_tool() -> RagQueryTool:
    # Module-scoped: building a RagQueryTool builds a real Milestone 25 app
    # (which in turn builds the real Milestone 19/21 RAG engines) -- a real,
    # non-trivial cold start. Reusing it across tests in this file is the
    # same "build once" discipline Milestone 19/25/30's own test suites use.
    return RagQueryTool()


class TestRagQueryTool:
    def test_health_check_is_real_and_true(self, rag_tool: RagQueryTool) -> None:
        assert rag_tool.health_check() is True

    def test_valid_in_domain_question_returns_grounded_answer(
        self, rag_tool: RagQueryTool
    ) -> None:
        result = rag_tool.call({"question": "What is retrieval-augmented generation?"})
        assert result.ok is True
        assert result.tool_name == "query_knowledge_base"
        assert result.output["grounded"] is True
        assert len(result.output["answer"]) > 0
        assert len(result.output["sources"]) >= 1

    def test_n_results_argument_is_honored(self, rag_tool: RagQueryTool) -> None:
        result = rag_tool.call(
            {"question": "What is retrieval-augmented generation?", "n_results": 1}
        )
        assert result.ok is True
        assert result.arguments["n_results"] == 1

    def test_out_of_range_n_results_is_rejected_before_any_http_call(
        self, rag_tool: RagQueryTool
    ) -> None:
        # The real tool's own schema validation must reject this -- not the
        # downstream Flask API's 422, which would also reject it but only
        # after a real (wasted) HTTP round trip.
        result = rag_tool.call({"question": "What is RAG?", "n_results": 20})
        assert result.ok is False
        assert "must be <= 10" in (result.error or "")

    def test_blank_question_is_rejected_before_any_http_call(self, rag_tool: RagQueryTool) -> None:
        result = rag_tool.call({"question": "   "})
        assert result.ok is False
        assert "must not be blank" in (result.error or "")

    def test_missing_required_argument_is_rejected(self, rag_tool: RagQueryTool) -> None:
        result = rag_tool.call({})
        assert result.ok is False
        assert "missing required" in (result.error or "")

    def test_unknown_argument_is_rejected(self, rag_tool: RagQueryTool) -> None:
        result = rag_tool.call({"question": "What is RAG?", "n_resultz": 3})
        assert result.ok is False
        assert "unknown argument" in (result.error or "")

    def test_result_is_json_serializable(self, rag_tool: RagQueryTool) -> None:
        import json

        result = rag_tool.call({"question": "What is RAG?"})
        json.dumps(result.to_dict())  # must not raise
