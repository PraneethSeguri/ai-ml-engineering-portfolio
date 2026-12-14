"""Tests for the real `StrOutputParser` reimplementation."""
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from output_parsers import StrOutputParser  # noqa: E402


def test_passes_through_plain_string_unchanged():
    assert StrOutputParser().invoke("hello") == "hello"


def test_extracts_content_attribute_from_message_like_objects():
    @dataclass
    class FakeMessage:
        content: str

    assert StrOutputParser().invoke(FakeMessage(content="hi there")) == "hi there"


def test_falls_back_to_str_for_anything_else():
    assert StrOutputParser().invoke(42) == "42"
