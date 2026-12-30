"""Milestone 53 -- request validation for the capstone's own `/chat`
endpoint, same "Pydantic does the validation Flask itself doesn't"
discipline Project 01's `service/schemas.py` established for `/predict`
(reused directly, not reinvented, for the rate limiter/logging below).

A chat turn's input shape is much simpler than a 30-feature prediction
request -- one free-text string -- so this is a one-field model, not a
port of `PredictionRequest`'s per-column validation. The real validation
work for *what that string means* (is it arithmetic, a diagnosis request,
a research question, or an attempted prompt injection) already happens
inside the graph itself (`routing.classify_route`, Milestone 43's
`scan_text`); this model's job is strictly the HTTP contract: reject a
missing/blank/non-string/oversized `message` field with a 422 before any
of that real work ever runs, the same "fail fast, cheaply, before the
expensive part" shape `PredictionRequest` uses for its 30 fields.
"""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

# A generous cap, not a tight one: the diagnosis route's own messages
# (Milestone 50) legitimately pack all 30 `key=value` feature pairs into
# one message, which can run a few hundred characters. 4000 is comfortably
# above that real worst case while still bounding how much text this
# service's own security scanners (`scan_text`) are asked to process per
# request.
MAX_MESSAGE_LENGTH = 4000


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=MAX_MESSAGE_LENGTH)

    @field_validator("message")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value
