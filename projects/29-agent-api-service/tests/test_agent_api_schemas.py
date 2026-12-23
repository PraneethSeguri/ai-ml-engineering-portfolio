from __future__ import annotations

import pytest
from agent_api_schemas import MAX_MESSAGE_LENGTH, SendMessageRequest
from pydantic import ValidationError


def test_valid_message_round_trips() -> None:
    req = SendMessageRequest.model_validate({"message": "hello"})
    assert req.message == "hello"


def test_blank_message_rejected() -> None:
    with pytest.raises(ValidationError):
        SendMessageRequest.model_validate({"message": "   "})


def test_empty_message_rejected() -> None:
    with pytest.raises(ValidationError):
        SendMessageRequest.model_validate({"message": ""})


def test_missing_message_rejected() -> None:
    with pytest.raises(ValidationError):
        SendMessageRequest.model_validate({})


def test_oversized_message_rejected() -> None:
    with pytest.raises(ValidationError):
        SendMessageRequest.model_validate({"message": "x" * (MAX_MESSAGE_LENGTH + 1)})


def test_message_at_exact_max_length_is_accepted() -> None:
    req = SendMessageRequest.model_validate({"message": "x" * MAX_MESSAGE_LENGTH})
    assert len(req.message) == MAX_MESSAGE_LENGTH
