"""Milestone 45: request-body validation, same Pydantic-over-Flask
discipline Milestones 25/40's own `api_schemas.py`/`agent_api_schemas.py`
established."""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

# Same reasoning Milestone 40's `SendMessageRequest` used for its own cap:
# generous enough for a real multi-sentence user turn.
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


class CreateSessionRequest(BaseModel):
    """Optional body of `POST /sessions` -- lets a caller pick which
    registry versions this session's tools/planner resolve to. Omitted (or
    an empty body) resolves both to the registry's current *active*
    version, same as every other registry-aware component in this repo."""

    answer_generator_version: str | None = None
    decomposer_version: str | None = None
