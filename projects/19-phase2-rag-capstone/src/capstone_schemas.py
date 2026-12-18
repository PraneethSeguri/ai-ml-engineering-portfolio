"""Request validation for the Phase 2 capstone API, following the same
Pydantic-closes-the-FastAPI-gap approach Milestones 3/19/25 already
established in this repo (see `projects/14-rag-api-service/src/
api_schemas.py`'s own docstring for why).

Two request bodies: `/query` (unchanged shape from Milestone 25's
`QueryRequest`, minus the `engine` field -- this capstone serves exactly
one, already-best engine: the guardrailed, cached pipeline, not a choice
between imperative/LCEL) and `/ingest` (new: the raw document record
shape Milestone 16's `loader.load_from_records` already validates,
re-validated here at the API boundary too so a malformed request gets a
422 immediately instead of becoming an SQS message that will only fail
later, at consume time).
"""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

MAX_QUESTION_LENGTH = 2000
MIN_N_RESULTS = 1
MAX_N_RESULTS = 10

# A real, enforced ceiling on ingested document size -- the same
# "resource-exhaustion surface" reasoning Milestone 19/25 already applied
# to question length, applied here to document text too: an API that
# accepts arbitrary-size document bodies without a ceiling is one
# oversized request away from a very large synchronous chunking pass.
MAX_DOCUMENT_TEXT_LENGTH = 50_000


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LENGTH)
    n_results: int = Field(default=3, ge=MIN_N_RESULTS, le=MAX_N_RESULTS)

    @field_validator("question")
    @classmethod
    def _question_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("question must not be blank or whitespace-only")
        return stripped


class IngestRequest(BaseModel):
    doc_id: str = Field(..., min_length=1, max_length=200)
    title: str = Field(..., min_length=1, max_length=300)
    source: str = Field(..., min_length=1, max_length=300)
    text: str = Field(..., min_length=1, max_length=MAX_DOCUMENT_TEXT_LENGTH)

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("text must not be blank or whitespace-only")
        return stripped
