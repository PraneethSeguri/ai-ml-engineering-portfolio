"""Tests for the real `PromptTemplate` reimplementation."""
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from prompts import PromptInputError, PromptTemplate, StringPromptValue  # noqa: E402


def test_from_template_extracts_input_variables():
    prompt = PromptTemplate.from_template("Answer {question} using {context}")
    assert prompt.input_variables == ["context", "question"]


def test_format_fills_in_all_variables():
    prompt = PromptTemplate.from_template("Q: {question}\nA:")
    assert prompt.format(question="What is RAG?") == "Q: What is RAG?\nA:"


def test_format_raises_prompt_input_error_on_missing_variable():
    prompt = PromptTemplate.from_template("Q: {question}")
    with pytest.raises(PromptInputError):
        prompt.format()


def test_invoke_returns_string_prompt_value_with_to_string():
    prompt = PromptTemplate.from_template("Hello {name}")
    result = prompt.invoke({"name": "World"})
    assert isinstance(result, StringPromptValue)
    assert result.to_string() == "Hello World"


def test_invoke_rejects_non_dict_input():
    prompt = PromptTemplate.from_template("Hello {name}")
    with pytest.raises(TypeError):
        prompt.invoke("not a dict")


def test_prompt_template_is_a_runnable_and_composes_with_pipe():
    from runnables import RunnableLambda

    prompt = PromptTemplate.from_template("Q: {question}")
    chain = prompt | RunnableLambda(lambda pv: pv.to_string().upper())
    assert chain.invoke({"question": "hi"}) == "Q: HI"
