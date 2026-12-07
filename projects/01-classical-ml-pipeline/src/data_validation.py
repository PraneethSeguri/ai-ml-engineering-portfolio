"""
Data/feature validation layer for the training-time pipeline (Milestone 7).

Milestone 3 already validates *serving-time* input (one row at a time, via
Pydantic in ``service/schemas.py``) before it reaches the model. This module
closes the matching gap on the *training-time* side: ``src/data.py`` and
``src/features.py`` currently assume whatever DataFrame they're handed is
well-formed (right columns, right dtypes, no missing values, physically
sane ranges) and will happily train a model on garbage if that assumption
is wrong — a silent correctness bug, not a crash, which is the worse kind.

Design choice: reuse ``service.schemas.RAW_FEATURE_NAMES`` as the single
source of truth for "what are the 30 raw columns," so the serving-time and
training-time validation layers can never silently drift apart (e.g. one
gets a column added/renamed and the other doesn't notice).

This module does NOT raise on the first problem it finds. It collects every
violation into one ``DataValidationError`` so a user fixing a bad dataset
gets the whole list in one pass instead of a frustrating one-error-at-a-time
loop (the same instinct FastAPI/Pydantic encode: report all field errors in
one response, not just the first).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from service.schemas import RAW_FEATURE_NAMES

TARGET_COL = "diagnosis"
VALID_TARGET_LABELS = {0, 1}

# Engineered ratio columns added by features.add_engineered_features(). Unlike
# the raw columns, these are *derived* (division of two raw columns), so a
# pathological raw row (e.g. mean radius == 0) could in principle produce a
# non-finite ratio even though every raw input was individually valid. They
# get their own, narrower check: must be finite if present, but are not
# required columns (a caller validating pre-engineering data won't have them
# yet).
ENGINEERED_RATIO_COLUMNS = ["radius_worst_to_mean_ratio", "area_worst_to_mean_ratio"]


class DataValidationError(ValueError):
    """Raised when a DataFrame fails one or more validation checks.

    ``errors`` holds every individual violation found (not just the first),
    in the order they were discovered, so a caller/log can show the full
    picture of what's wrong with the data in one shot.
    """

    def __init__(self, errors: list[str]):
        self.errors = list(errors)
        message = f"{len(self.errors)} data validation error(s):\n  - " + "\n  - ".join(
            self.errors
        )
        super().__init__(message)


@dataclass
class ValidationReport:
    """Structured result of a validation run, for programmatic use (e.g.
    logging a validation summary) in addition to the exception's text."""

    is_valid: bool
    n_rows: int
    errors: list[str] = field(default_factory=list)

    def raise_if_invalid(self) -> None:
        if not self.is_valid:
            raise DataValidationError(self.errors)


def _check_required_columns(df: pd.DataFrame, required: list[str], errors: list[str]) -> set[str]:
    """Returns the subset of `required` actually present, so later checks
    can skip columns we already know are missing (avoids a KeyError pileup
    on top of the one real problem)."""
    missing = [c for c in required if c not in df.columns]
    if missing:
        errors.append(f"missing required column(s): {missing}")
    return set(required) - set(missing)


def _check_no_missing_values(df: pd.DataFrame, columns: list[str], errors: list[str]) -> None:
    for col in columns:
        n_missing = int(df[col].isna().sum())
        if n_missing:
            errors.append(f"column {col!r} has {n_missing} missing (NaN/null) value(s)")


def _check_numeric_dtype(df: pd.DataFrame, columns: list[str], errors: list[str]) -> list[str]:
    """Returns the subset of `columns` that are actually numeric, so range
    checks below don't try to compare strings/objects to a number and
    raise a confusing TypeError on top of the real problem."""
    numeric_cols = []
    for col in columns:
        if pd.api.types.is_numeric_dtype(df[col]):
            numeric_cols.append(col)
        else:
            errors.append(
                f"column {col!r} is not numeric (dtype={df[col].dtype}); "
                "every raw feature in this dataset is a physical measurement"
            )
    return numeric_cols


def _check_finite_and_non_negative(
    df: pd.DataFrame, columns: list[str], errors: list[str], *, allow_negative: bool = False
) -> None:
    for col in columns:
        values = df[col]
        non_finite_mask = ~values.apply(lambda v: isinstance(v, (int, float)) and math.isfinite(v))
        n_non_finite = int(non_finite_mask.sum())
        if n_non_finite:
            bad_idx = df.index[non_finite_mask].tolist()[:5]
            errors.append(
                f"column {col!r} has {n_non_finite} non-finite value(s) "
                f"(NaN/inf), e.g. at index {bad_idx}"
            )
        if not allow_negative:
            finite_values = values[~non_finite_mask]
            negative_mask = finite_values < 0
            n_negative = int(negative_mask.sum())
            if n_negative:
                bad_idx = finite_values.index[negative_mask].tolist()[:5]
                errors.append(
                    f"column {col!r} has {n_negative} negative value(s), e.g. at "
                    f"index {bad_idx} — every raw feature in this dataset is a "
                    "non-negative physical measurement"
                )


def _check_target_labels(df: pd.DataFrame, target_col: str, errors: list[str]) -> None:
    if target_col not in df.columns:
        return
    labels = set(pd.unique(df[target_col]))
    invalid = labels - VALID_TARGET_LABELS
    if invalid:
        errors.append(
            f"target column {target_col!r} contains label(s) outside "
            f"{sorted(VALID_TARGET_LABELS)}: {sorted(invalid, key=str)}"
        )


def validate_raw_dataframe(
    df: pd.DataFrame,
    *,
    target_col: str = TARGET_COL,
    require_target: bool = True,
) -> ValidationReport:
    """Validate a raw (pre-feature-engineering) training DataFrame.

    Checks, in order:
    1. Not empty (zero rows).
    2. All 30 raw feature columns (`RAW_FEATURE_NAMES`, the same list the
       serving-time schema uses) are present.
    3. Those columns have no missing values.
    4. Those columns are numeric dtype.
    5. Those columns are finite and non-negative (every raw feature in this
       dataset is a non-negative physical measurement — same physical-range
       assumption `service/schemas.py` already encodes for one row at a
       time; this is the training-time equivalent over a whole dataset).
    6. If `require_target` (default True), the target column is present,
       has no missing values, and only contains the dataset's two valid
       encoded labels (0=malignant, 1=benign).

    Does not raise by itself — returns a `ValidationReport`. Call
    `.raise_if_invalid()` on the result (or just use `run_pipeline`, which
    already does this) to turn a bad report into a `DataValidationError`.
    """
    errors: list[str] = []

    if len(df) == 0:
        errors.append("dataframe is empty (0 rows)")
        return ValidationReport(is_valid=False, n_rows=0, errors=errors)

    present_feature_cols = _check_required_columns(df, RAW_FEATURE_NAMES, errors)
    present_feature_cols = [c for c in RAW_FEATURE_NAMES if c in present_feature_cols]

    _check_no_missing_values(df, present_feature_cols, errors)
    numeric_feature_cols = _check_numeric_dtype(df, present_feature_cols, errors)
    _check_finite_and_non_negative(df, numeric_feature_cols, errors)

    if require_target:
        if target_col not in df.columns:
            errors.append(f"missing required target column: {target_col!r}")
        else:
            _check_no_missing_values(df, [target_col], errors)
            _check_target_labels(df, target_col, errors)

    return ValidationReport(is_valid=not errors, n_rows=len(df), errors=errors)


def validate_engineered_dataframe(df: pd.DataFrame) -> ValidationReport:
    """Validate a DataFrame *after* `features.add_engineered_features` has
    run. Only checks the derived ratio columns (if present) are finite —
    the raw columns were already checked by `validate_raw_dataframe` before
    engineering ran, and re-checking them here would be redundant.

    A ratio column can go non-finite (e.g. divide-by-zero -> inf, or
    0/0 -> NaN) even when every raw input passed validation, which is
    exactly the case this check exists to catch — it's a property of the
    *derived* data, not something `validate_raw_dataframe` could have seen.
    """
    errors: list[str] = []
    present_ratio_cols = [c for c in ENGINEERED_RATIO_COLUMNS if c in df.columns]
    _check_finite_and_non_negative(df, present_ratio_cols, errors, allow_negative=True)
    return ValidationReport(is_valid=not errors, n_rows=len(df), errors=errors)
