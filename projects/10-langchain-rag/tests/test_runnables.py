"""Tests for the real, from-scratch `Runnable`/LCEL reimplementation in
`src/runnables.py` -- pure unit tests of the composition mechanics
themselves (no vector store, no embedder, no generator involved), proving
`|` piping, dict-to-`RunnableParallel` coercion, `RunnablePassthrough`,
sequence flattening, and the real error LangChain itself raises for an
uncomposable right-hand side.
"""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from runnables import (  # noqa: E402
    Runnable,
    RunnableLambda,
    RunnableParallel,
    RunnablePassthrough,
    RunnableSequence,
)


def test_runnable_lambda_invoke():
    double = RunnableLambda(lambda x: x * 2)
    assert double.invoke(5) == 10


def test_runnable_lambda_batch_calls_invoke_per_item():
    double = RunnableLambda(lambda x: x * 2)
    assert double.batch([1, 2, 3]) == [2, 4, 6]


def test_pipe_operator_builds_runnable_sequence():
    double = RunnableLambda(lambda x: x * 2)
    add_one = RunnableLambda(lambda x: x + 1)
    chain = double | add_one
    assert isinstance(chain, RunnableSequence)
    assert chain.invoke(3) == 7  # (3*2)+1


def test_pipe_operator_coerces_plain_function_on_the_right():
    double = RunnableLambda(lambda x: x * 2)
    chain = double | (lambda x: x - 1)
    assert chain.invoke(10) == 19  # (10*2)-1


def test_chained_pipes_flatten_into_one_sequence_not_nested():
    a = RunnableLambda(lambda x: x + 1)
    b = RunnableLambda(lambda x: x * 2)
    c = RunnableLambda(lambda x: x - 3)
    chain = a | b | c
    assert isinstance(chain, RunnableSequence)
    assert len(chain.steps) == 3  # flattened, not RunnableSequence(RunnableSequence, c)
    assert chain.invoke(1) == 1  # ((1+1)*2)-3 == 1


def test_runnable_passthrough_returns_input_unchanged():
    passthrough = RunnablePassthrough()
    assert passthrough.invoke("hello") == "hello"
    assert passthrough.invoke({"a": 1}) == {"a": 1}


def test_runnable_parallel_runs_all_branches_against_same_input():
    double = RunnableLambda(lambda x: x * 2)
    square = RunnableLambda(lambda x: x * x)
    parallel = RunnableParallel({"doubled": double, "squared": square, "raw": RunnablePassthrough()})
    assert parallel.invoke(3) == {"doubled": 6, "squared": 9, "raw": 3}


def test_dict_literal_is_auto_coerced_to_runnable_parallel_via_pipe():
    """The exact real-LCEL idiom: `{"a": ..., "b": ...} | next_step`."""
    double = RunnableLambda(lambda x: x * 2)
    chain = {"doubled": double, "raw": RunnablePassthrough()} | RunnableLambda(
        lambda d: d["doubled"] + d["raw"]
    )
    assert isinstance(chain, RunnableSequence)
    assert chain.invoke(4) == 12  # doubled=8, raw=4 -> 12


def test_runnable_sequence_requires_at_least_two_steps():
    with pytest.raises(ValueError):
        RunnableSequence([RunnableLambda(lambda x: x)])


def test_or_with_uncomposable_value_raises_type_error():
    double = RunnableLambda(lambda x: x * 2)
    with pytest.raises(TypeError):
        double | 5  # an int is neither a Runnable, dict, nor callable


def test_runnable_is_abstract_and_cannot_be_instantiated_directly():
    with pytest.raises(TypeError):
        Runnable()  # abstract -- real LangChain's own Runnable is also abstract


def test_runnable_sequence_propagates_exception_from_any_step():
    def boom(_x):
        raise RuntimeError("step failed")

    chain = RunnableLambda(lambda x: x) | RunnableLambda(boom)
    with pytest.raises(RuntimeError, match="step failed"):
        chain.invoke(1)
