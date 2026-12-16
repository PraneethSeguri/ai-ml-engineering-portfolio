"""Request validation for `/query`, via Pydantic -- the same approach
Milestone 3's `service/schemas.py` and Milestone 19's `src/schemas.py`
already established in this repo: Flask has no FastAPI-style built-in
request validation, and Pydantic (already installed; no network access to
install anything else) closes that gap explicitly.

New in this milestone: an `engine` field, since this API is explicitly
"Milestone 19/21" -- it can route a query to either the Milestone 19
imperative `RagPipeline` or the Milestone 21 LCEL `LangChainRagApp`, so a
caller (or this project's own tests) can compare the two engines behind
the exact same hardened HTTP surface.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

# Same ceiling Milestone 19 chose, for the same reason (see that project's
# schemas.py docstring): bounds the resource-exhaustion surface of scoring
# an unbounded question string against retrieved context.
MAX_QUESTION_LENGTH = 2000
MIN_N_RESULTS = 1
MAX_N_RESULTS = 10

EngineName = Literal["imperative", "lcel"]
DEFAULT_ENGINE: EngineName = "imperative"


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_LENGTH)
    n_results: int = Field(default=3, ge=MIN_N_RESULTS, le=MAX_N_RESULTS)
    engine: EngineName = Field(default=DEFAULT_ENGINE)

    @field_validator("question")
    @classmethod
    def _question_not_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("question must not be blank or whitespace-only")
        return stripped
