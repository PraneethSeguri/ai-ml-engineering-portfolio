"""Request validation for `/query`, via Pydantic -- the same validation
approach Milestone 3's `service/schemas.py` already established in this
repo for the same reason: Flask has no FastAPI-style built-in request
validation, and Pydantic (already installed; no network access to install
anything else) closes that gap explicitly rather than hand-rolling
`if "question" not in body: ...` checks in the route handler.
"""
from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

# A generous but real ceiling: this project's extractive generator scores
# every sentence in the retrieved context against the *whole* question text,
# so an unbounded question length is a real (if minor) resource-exhaustion
# surface for a public endpoint. 2000 characters is far beyond any genuine
# natural-language question while still being small enough to score fast.
MAX_QUESTION_LENGTH = 2000
MIN_N_RESULTS = 1
MAX_N_RESULTS = 10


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
