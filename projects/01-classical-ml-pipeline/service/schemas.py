"""
Request/response schemas for the model-serving API (Milestone 3).

Uses Pydantic for input validation: the 30 raw measurements that
``sklearn``'s Breast Cancer Wisconsin dataset ships with, each required,
each constrained to be a finite, non-negative number (every one of these
30 columns is a physical measurement — radius, area, texture, smoothness,
etc. — and is non-negative in the real dataset, so a negative value is a
client error worth rejecting before it ever reaches the model).

Field names in the raw dataset contain spaces ("mean radius"), which are
not valid Python identifiers, so each field is declared with a safe
snake_case attribute name and a Pydantic ``alias`` equal to the real
column name. Clients send JSON using the original, human-readable column
names (e.g. ``"mean radius"``); ``populate_by_name`` also lets tests/other
Python code construct the model with the snake_case kwargs directly.
"""
from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Order matters: this must match the column order the model/scaler were
# fit on (see src/data.py / sklearn's load_breast_cancer(as_frame=True)).
RAW_FEATURE_NAMES: list[str] = [
    "mean radius",
    "mean texture",
    "mean perimeter",
    "mean area",
    "mean smoothness",
    "mean compactness",
    "mean concavity",
    "mean concave points",
    "mean symmetry",
    "mean fractal dimension",
    "radius error",
    "texture error",
    "perimeter error",
    "area error",
    "smoothness error",
    "compactness error",
    "concavity error",
    "concave points error",
    "symmetry error",
    "fractal dimension error",
    "worst radius",
    "worst texture",
    "worst perimeter",
    "worst area",
    "worst smoothness",
    "worst compactness",
    "worst concavity",
    "worst concave points",
    "worst symmetry",
    "worst fractal dimension",
]


def _safe_attr_name(raw_name: str) -> str:
    """"mean radius" -> "mean_radius" (a valid Python identifier)."""
    return raw_name.replace(" ", "_")


class PredictionRequest(BaseModel):
    """One sample's worth of the 30 raw Breast Cancer Wisconsin features."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    # One Field(...) per raw column, required, aliased to its real name.
    mean_radius: float = Field(..., alias="mean radius")
    mean_texture: float = Field(..., alias="mean texture")
    mean_perimeter: float = Field(..., alias="mean perimeter")
    mean_area: float = Field(..., alias="mean area")
    mean_smoothness: float = Field(..., alias="mean smoothness")
    mean_compactness: float = Field(..., alias="mean compactness")
    mean_concavity: float = Field(..., alias="mean concavity")
    mean_concave_points: float = Field(..., alias="mean concave points")
    mean_symmetry: float = Field(..., alias="mean symmetry")
    mean_fractal_dimension: float = Field(..., alias="mean fractal dimension")
    radius_error: float = Field(..., alias="radius error")
    texture_error: float = Field(..., alias="texture error")
    perimeter_error: float = Field(..., alias="perimeter error")
    area_error: float = Field(..., alias="area error")
    smoothness_error: float = Field(..., alias="smoothness error")
    compactness_error: float = Field(..., alias="compactness error")
    concavity_error: float = Field(..., alias="concavity error")
    concave_points_error: float = Field(..., alias="concave points error")
    symmetry_error: float = Field(..., alias="symmetry error")
    fractal_dimension_error: float = Field(..., alias="fractal dimension error")
    worst_radius: float = Field(..., alias="worst radius")
    worst_texture: float = Field(..., alias="worst texture")
    worst_perimeter: float = Field(..., alias="worst perimeter")
    worst_area: float = Field(..., alias="worst area")
    worst_smoothness: float = Field(..., alias="worst smoothness")
    worst_compactness: float = Field(..., alias="worst compactness")
    worst_concavity: float = Field(..., alias="worst concavity")
    worst_concave_points: float = Field(..., alias="worst concave points")
    worst_symmetry: float = Field(..., alias="worst symmetry")
    worst_fractal_dimension: float = Field(..., alias="worst fractal dimension")

    @field_validator("*")
    @classmethod
    def _must_be_finite_and_non_negative(cls, value: float, info) -> float:
        if not math.isfinite(value):
            raise ValueError(f"{info.field_name} must be a finite number, got {value!r}")
        if value < 0:
            raise ValueError(f"{info.field_name} must be >= 0, got {value!r}")
        return value

    def to_ordered_dict(self) -> dict[str, float]:
        """Return {raw_column_name: value} in RAW_FEATURE_NAMES order."""
        return {name: getattr(self, _safe_attr_name(name)) for name in RAW_FEATURE_NAMES}


class PredictionResponse(BaseModel):
    model_config = ConfigDict()

    model_name: str
    predicted_class: int
    predicted_label: str
    probability_malignant: float
    probability_benign: float
