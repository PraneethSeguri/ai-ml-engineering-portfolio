"""Milestone 40: request-body validation, same Pydantic-over-Flask
discipline Milestone 25's `api_schemas.py` (`QueryRequest`) established.
"""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

# A conversational turn is a chat message, not a RAG question -- generous
# enough for a real multi-sentence user turn, still a real, enforced
# ceiling (same reasoning Milestone 25's `QueryRequest.question` used for
# its own 2,000-char cap, raised here since a planning-agent message can
# legitimately be several decomposed sentences long).
MAX_MESSAGE_LENGTH = 4000


class SendMessageRequest(BaseModel):
    """Body of `POST /sessions/<session_id>/messages`."""

    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LENGTH)

    @field_validator("message")
    @classmethod
    def _message_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value
