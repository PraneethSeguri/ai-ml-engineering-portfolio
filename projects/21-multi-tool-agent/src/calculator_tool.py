"""Milestone 32: `CalculatorTool`, the second tool -- a genuinely different
domain from Milestone 31's `RagQueryTool` (arithmetic over user-supplied
numbers vs. retrieval over an indexed text corpus), which is the whole point
of this milestone: a *multi*-tool agent needs at least two tools whose
domains don't overlap, so the tool-*selection* logic (not just the tool
contract) has something real to distinguish between.

**Why not `eval()`:** Python's built-in `eval()` on a user-supplied string is
a textbook code-injection vector (`eval("__import__('os').system('rm -rf /')")`
is valid Python). A real tool-calling agent hands a tool arbitrary,
untrusted, LLM-produced (here: user-produced) text, so a tool that evaluates
"an expression" must not be able to execute arbitrary code no matter what
string it's given. This module instead parses the expression into Python's
own `ast` module and walks the resulting tree, allowing only a fixed,
closed set of node types (numeric literals, the four arithmetic binary
operators, unary +/-, and parentheses via normal AST nesting) and rejecting
*everything* else -- including, explicitly and by test, function calls,
name lookups, attribute access, subscripting, and string literals. This is
the real, standard safe-arithmetic-evaluator pattern (not a naive
regex-based filter, which is well known to be bypassable).
"""
from __future__ import annotations

import ast
import operator
from typing import Any

from tool_access import ToolArgumentError, ToolExecutionError, ToolParameter, ToolResult, ToolSpec

# The closed set of binary/unary operators this evaluator supports. Deliberately
# small: real production safe-evaluators (e.g. `asteval`, `simpleeval`) use the
# exact same allowlist-of-ast-node-types strategy; this is that strategy
# reimplemented from scratch so this project owns and tests every line of the
# security boundary itself, rather than depending on a third-party package
# this offline environment can't install anyway (see `README.md` toolchain
# note).
_BIN_OPS: dict[type[ast.operator], Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_UNARY_OPS: dict[type[ast.unaryop], Any] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_MAX_EXPRESSION_LENGTH = 200
# A hard power-size cap: `9**9**9` is a syntactically tiny, perfectly "safe"
# (no code execution) expression that would still exhaust memory/CPU trying
# to compute a number with millions of digits -- a real resource-exhaustion
# risk distinct from the code-injection risk `eval()` poses, and one a naive
# "just block eval" fix wouldn't catch. Caught here by bounding both operands
# of any `**` before it's evaluated, not by catching the resulting
# (potentially very slow) computation after the fact.
_MAX_POW_OPERAND = 1_000_000
_MAX_POW_EXPONENT = 1_000


class UnsafeExpressionError(ToolArgumentError):
    """Raised when an expression contains a construct outside the allowed,
    closed arithmetic grammar (anything that isn't a number, +, -, *, /, //,
    %, **, unary +/-, or parentheses)."""


def _safe_eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise UnsafeExpressionError(
                f"only numeric literals are allowed, got {node.value!r}"
            )
        return node.value
    if isinstance(node, ast.BinOp):
        op_fn = _BIN_OPS.get(type(node.op))
        if op_fn is None:
            raise UnsafeExpressionError(
                f"operator '{type(node.op).__name__}' is not allowed"
            )
        left = _safe_eval_node(node.left)
        right = _safe_eval_node(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(left) > _MAX_POW_OPERAND or abs(right) > _MAX_POW_EXPONENT:
                raise ToolExecutionError(
                    "exponentiation operands exceed this tool's safety cap "
                    f"(base <= {_MAX_POW_OPERAND}, exponent <= {_MAX_POW_EXPONENT})"
                )
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ToolExecutionError("division by zero")
        return op_fn(left, right)
    if isinstance(node, ast.UnaryOp):
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise UnsafeExpressionError(
                f"unary operator '{type(node.op).__name__}' is not allowed"
            )
        return op_fn(_safe_eval_node(node.operand))
    # Everything else -- Name (variable lookup), Call (function calls),
    # Attribute (attribute access), Subscript, Str/JoinedStr, Compare,
    # BoolOp, Lambda, comprehensions, etc. -- is deliberately rejected by
    # this single fallthrough rather than enumerated as its own "forbidden"
    # branch, so a *new* AST node type Python ever adds is rejected by
    # default (fail closed) instead of silently allowed (fail open).
    raise UnsafeExpressionError(
        f"expression contains a disallowed construct: {type(node).__name__}"
    )


def safe_eval_arithmetic(expression: str) -> float:
    """Parse and evaluate `expression` using only a closed arithmetic
    grammar. Raises `UnsafeExpressionError` (a `ToolArgumentError`) for any
    non-arithmetic construct, and `ToolExecutionError` for a runtime
    arithmetic failure (division by zero, an over-cap exponentiation) that
    is syntactically valid but can't actually be computed safely/at all."""
    if len(expression) > _MAX_EXPRESSION_LENGTH:
        raise UnsafeExpressionError(
            f"expression exceeds the maximum allowed length of "
            f"{_MAX_EXPRESSION_LENGTH} characters"
        )
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise UnsafeExpressionError(f"'{expression}' is not a valid arithmetic expression") from exc
    return _safe_eval_node(tree)


class CalculatorTool:
    """The agent's second tool: safe arithmetic expression evaluation.

    Built once, called many times, same "no per-call setup cost" discipline
    as `RagQueryTool` -- here there's nothing to build (no app/index to
    construct), but the shape matches so `MultiToolAgent` can treat every
    tool identically.
    """

    spec = ToolSpec(
        name="calculate",
        description=(
            "Evaluates a plain arithmetic expression and returns the numeric "
            "result. Use this tool whenever the user asks a math/arithmetic "
            "question (addition, subtraction, multiplication, division, "
            "exponentiation, or a combination with parentheses) -- NOT for "
            "machine-learning knowledge-base questions, which belong to the "
            "query_knowledge_base tool instead."
        ),
        parameters=(
            ToolParameter(
                name="expression",
                type="string",
                required=True,
                description=(
                    "A plain arithmetic expression using only numbers, "
                    "parentheses, and the operators + - * / // % ** "
                    "(e.g. '(3 + 4) * 2')."
                ),
            ),
        ),
    )

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            validated = self.spec.validate_arguments(arguments)
        except ToolArgumentError as exc:
            return ToolResult(
                tool_name=self.spec.name, arguments=arguments, ok=False, error=str(exc)
            )

        expression = validated["expression"]
        try:
            value = safe_eval_arithmetic(expression)
        except (UnsafeExpressionError, ToolExecutionError) as exc:
            return ToolResult(
                tool_name=self.spec.name, arguments=validated, ok=False, error=str(exc)
            )

        return ToolResult(
            tool_name=self.spec.name,
            arguments=validated,
            ok=True,
            output={"expression": expression, "result": value},
        )
