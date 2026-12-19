from __future__ import annotations

import pytest
from calculator_tool import (
    CalculatorTool,
    UnsafeExpressionError,
    safe_eval_arithmetic,
)
from tool_access import ToolExecutionError

# --- safe_eval_arithmetic: real arithmetic correctness ---------------------


@pytest.mark.parametrize(
    "expression,expected",
    [
        ("2 + 2", 4),
        ("10 - 3", 7),
        ("4 * 5", 20),
        ("9 / 2", 4.5),
        ("9 // 2", 4),
        ("9 % 2", 1),
        ("2 ** 10", 1024),
        ("(3 + 4) * 2", 14),
        ("-5 + 3", -2),
        ("+5", 5),
        ("3.5 + 1.5", 5.0),
        ("((1 + 2) * (3 + 4))", 21),
    ],
)
def test_safe_eval_arithmetic_computes_correct_results(expression: str, expected: float) -> None:
    assert safe_eval_arithmetic(expression) == expected


def test_safe_eval_arithmetic_division_by_zero_raises_execution_error() -> None:
    with pytest.raises(ToolExecutionError, match="division by zero"):
        safe_eval_arithmetic("1 / 0")


def test_safe_eval_arithmetic_floor_division_by_zero_raises_execution_error() -> None:
    with pytest.raises(ToolExecutionError, match="division by zero"):
        safe_eval_arithmetic("1 // 0")


def test_safe_eval_arithmetic_modulo_by_zero_raises_execution_error() -> None:
    with pytest.raises(ToolExecutionError, match="division by zero"):
        safe_eval_arithmetic("1 % 0")


def test_safe_eval_arithmetic_oversized_power_base_is_capped() -> None:
    with pytest.raises(ToolExecutionError, match="safety cap"):
        safe_eval_arithmetic("10000000 ** 2")


def test_safe_eval_arithmetic_oversized_power_exponent_is_capped() -> None:
    with pytest.raises(ToolExecutionError, match="safety cap"):
        safe_eval_arithmetic("9 ** 9999999")


def test_safe_eval_arithmetic_legitimately_large_but_in_bounds_power_still_works() -> None:
    # 2 ** 100 is a real, large-but-fast-to-compute result well within both
    # caps -- proving the cap is on the *operand sizes*, not on the result's
    # magnitude.
    assert safe_eval_arithmetic("2 ** 100") == 2**100


# --- the real security boundary: everything that is NOT arithmetic ---------


@pytest.mark.parametrize(
    "malicious_expression",
    [
        "__import__('os').system('echo pwned')",
        "open('/etc/passwd').read()",
        "().__class__.__bases__[0]",
        "[x for x in range(10)]",
        "lambda: 1",
        "1 if True else 2",
        "'a' + 'b'",
        "a + 1",  # a bare name lookup
        "len([1, 2, 3])",
        "1 == 1",
        "True + 1",  # bool literal must not be treated as a plain number
    ],
)
def test_safe_eval_arithmetic_rejects_every_non_arithmetic_construct(
    malicious_expression: str,
) -> None:
    with pytest.raises(UnsafeExpressionError):
        safe_eval_arithmetic(malicious_expression)


def test_safe_eval_arithmetic_rejects_syntactically_invalid_input() -> None:
    with pytest.raises(UnsafeExpressionError):
        safe_eval_arithmetic("3 + + + ")


def test_safe_eval_arithmetic_rejects_expression_over_max_length() -> None:
    too_long = "1+" * 150 + "1"
    with pytest.raises(UnsafeExpressionError, match="maximum allowed length"):
        safe_eval_arithmetic(too_long)


def test_safe_eval_arithmetic_rejects_empty_string() -> None:
    with pytest.raises(UnsafeExpressionError):
        safe_eval_arithmetic("")


# --- CalculatorTool: the ToolSpec/ToolResult contract -----------------------


def test_calculator_tool_spec_has_one_required_string_parameter() -> None:
    schema = CalculatorTool.spec.to_schema()
    assert schema["name"] == "calculate"
    assert schema["parameters"]["required"] == ["expression"]
    assert schema["parameters"]["properties"]["expression"]["type"] == "string"


def test_calculator_tool_call_returns_ok_result_with_expression_and_value() -> None:
    tool = CalculatorTool()
    result = tool.call({"expression": "6 * 7"})
    assert result.ok is True
    assert result.tool_name == "calculate"
    assert result.output["expression"] == "6 * 7"
    assert result.output["result"] == 42


def test_calculator_tool_call_missing_required_argument_fails_cleanly() -> None:
    tool = CalculatorTool()
    result = tool.call({})
    assert result.ok is False
    assert "missing required argument" in result.error


def test_calculator_tool_call_unknown_argument_fails_cleanly() -> None:
    tool = CalculatorTool()
    result = tool.call({"expression": "1 + 1", "n_results": 3})
    assert result.ok is False
    assert "unknown argument" in result.error


def test_calculator_tool_call_blank_expression_fails_cleanly() -> None:
    tool = CalculatorTool()
    result = tool.call({"expression": "   "})
    assert result.ok is False
    assert "must not be blank" in result.error


def test_calculator_tool_call_malicious_expression_fails_cleanly_not_an_exception() -> None:
    # The whole point of routing everything through ToolResult: a malicious
    # or malformed argument is a normal, handled failure -- it must never
    # propagate as a raised exception out of `call()`, the same contract
    # Milestone 31's `RagQueryTool.call()` already honors.
    tool = CalculatorTool()
    result = tool.call({"expression": "__import__('os').system('echo pwned')"})
    assert result.ok is False
    assert result.output == {}
    assert "disallowed construct" in result.error


def test_calculator_tool_call_division_by_zero_fails_cleanly_not_an_exception() -> None:
    tool = CalculatorTool()
    result = tool.call({"expression": "5 / 0"})
    assert result.ok is False
    assert "division by zero" in result.error


def test_calculator_tool_json_serializable_result() -> None:
    import json

    tool = CalculatorTool()
    result = tool.call({"expression": "2 + 2"})
    json.dumps(result.to_dict())  # must not raise
