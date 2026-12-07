"""
Tests for the Milestone 7 training-time data/feature validation layer
(`src/data_validation.py`).

Covers both directions explicitly, per the milestone's own requirement:
valid input must pass cleanly, and several distinct kinds of intentionally
invalid input must each be caught with a clear, specific error message
(not just "something is wrong").
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src import data as data_mod
from src import features as features_mod
from src.data_validation import (
    DataValidationError,
    ENGINEERED_RATIO_COLUMNS,
    RAW_FEATURE_NAMES,
    TARGET_COL,
    validate_engineered_dataframe,
    validate_raw_dataframe,
)


@pytest.fixture
def valid_df() -> pd.DataFrame:
    """A real, untouched slice of the actual dataset — this must always
    pass validation, or the validator is too strict for real data."""
    return data_mod.load_raw_dataframe()


def test_valid_real_dataset_passes_validation(valid_df):
    report = validate_raw_dataframe(valid_df)
    assert report.is_valid is True
    assert report.errors == []
    assert report.n_rows == len(valid_df)
    # Must not raise.
    report.raise_if_invalid()


def test_valid_dataset_without_target_passes_when_target_not_required(valid_df):
    df_no_target = valid_df.drop(columns=[TARGET_COL])
    report = validate_raw_dataframe(df_no_target, require_target=False)
    assert report.is_valid is True


def test_empty_dataframe_is_rejected(valid_df):
    empty = valid_df.iloc[0:0]
    report = validate_raw_dataframe(empty)
    assert report.is_valid is False
    assert any("empty" in e for e in report.errors)
    assert report.n_rows == 0
    with pytest.raises(DataValidationError):
        report.raise_if_invalid()


def test_missing_required_column_is_reported_by_name(valid_df):
    broken = valid_df.drop(columns=["mean radius"])
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert any("mean radius" in e and "missing" in e for e in report.errors)


def test_missing_target_column_is_reported(valid_df):
    broken = valid_df.drop(columns=[TARGET_COL])
    report = validate_raw_dataframe(broken, require_target=True)
    assert report.is_valid is False
    assert any(TARGET_COL in e and "missing" in e for e in report.errors)


def test_nan_value_in_feature_column_is_rejected(valid_df):
    broken = valid_df.copy()
    broken.loc[broken.index[0], "mean radius"] = np.nan
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert any("mean radius" in e and "missing" in e for e in report.errors)


def test_negative_value_is_rejected(valid_df):
    broken = valid_df.copy()
    broken.loc[broken.index[0], "mean area"] = -5.0
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert any("mean area" in e and "negative" in e for e in report.errors)


def test_infinite_value_is_rejected(valid_df):
    broken = valid_df.copy()
    broken.loc[broken.index[0], "mean texture"] = math.inf
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert any("mean texture" in e and "non-finite" in e for e in report.errors)


def test_non_numeric_column_is_rejected(valid_df):
    broken = valid_df.copy()
    broken["mean radius"] = broken["mean radius"].astype(object)
    broken.loc[broken.index[0], "mean radius"] = "not-a-number"
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert any("mean radius" in e and "not numeric" in e for e in report.errors)


def test_non_numeric_column_does_not_also_crash_the_range_check(valid_df):
    """A non-numeric column should produce exactly one clear dtype error,
    not also blow up the finite/non-negative check with a TypeError from
    comparing a string to a number."""
    broken = valid_df.copy()
    broken["mean radius"] = "oops"
    report = validate_raw_dataframe(broken)  # must not raise TypeError
    assert report.is_valid is False


def test_invalid_target_label_is_rejected(valid_df):
    broken = valid_df.copy()
    broken.loc[broken.index[0], TARGET_COL] = 2
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert any(TARGET_COL in e and "label" in e for e in report.errors)


def test_multiple_problems_are_all_reported_in_one_pass(valid_df):
    """The whole point of collecting errors instead of raising on the
    first one: a dataset with several distinct problems should surface
    all of them together."""
    broken = valid_df.drop(columns=["mean radius"]).copy()
    broken.loc[broken.index[0], "mean area"] = -1.0
    broken.loc[broken.index[1], TARGET_COL] = 99
    report = validate_raw_dataframe(broken)
    assert report.is_valid is False
    assert len(report.errors) >= 3
    joined = " | ".join(report.errors)
    assert "mean radius" in joined and "missing" in joined
    assert "mean area" in joined and "negative" in joined
    assert TARGET_COL in joined and "label" in joined


def test_data_validation_error_message_lists_every_error():
    err = DataValidationError(["problem one", "problem two"])
    assert "problem one" in str(err)
    assert "problem two" in str(err)
    assert err.errors == ["problem one", "problem two"]


def test_raw_feature_names_matches_the_serving_schema_source_of_truth(valid_df):
    """Guards against the training-time and serving-time validators
    silently drifting apart: both must agree on the same 30 columns."""
    from service.schemas import RAW_FEATURE_NAMES as SERVICE_RAW_FEATURE_NAMES

    assert RAW_FEATURE_NAMES == SERVICE_RAW_FEATURE_NAMES
    assert set(RAW_FEATURE_NAMES) <= set(valid_df.columns)


# --- Engineered (post-feature-engineering) validation ---


def test_valid_engineered_dataframe_passes(valid_df):
    engineered = features_mod.add_engineered_features(valid_df)
    report = validate_engineered_dataframe(engineered)
    assert report.is_valid is True


def test_engineered_dataframe_with_no_ratio_columns_passes(valid_df):
    """A raw (pre-engineering) dataframe has none of the ratio columns yet
    — that's fine, they're optional-if-absent, not required."""
    report = validate_engineered_dataframe(valid_df)
    assert report.is_valid is True


def test_divide_by_zero_ratio_produces_non_finite_value_and_is_caught(valid_df):
    """A pathological raw row (mean radius == 0) can make the *derived*
    ratio column non-finite even though the raw inputs were each
    individually valid numbers — this is exactly the gap
    validate_engineered_dataframe exists to catch."""
    broken = valid_df.copy()
    broken.loc[broken.index[0], "mean radius"] = 0.0
    engineered = features_mod.add_engineered_features(broken)
    ratio_col = "radius_worst_to_mean_ratio"
    assert math.isinf(engineered.loc[broken.index[0], ratio_col])

    report = validate_engineered_dataframe(engineered)
    assert report.is_valid is False
    assert any(ratio_col in e and "non-finite" in e for e in report.errors)


def test_engineered_ratio_columns_allow_values_outside_zero_one(valid_df):
    """Unlike raw features, ratio columns aren't bounded at 1.0 (a
    worst-to-mean ratio is almost always > 1), so the engineered-data
    check must not reject large-but-finite ratios."""
    engineered = features_mod.add_engineered_features(valid_df)
    for col in ENGINEERED_RATIO_COLUMNS:
        assert (engineered[col] > 0).any()
    report = validate_engineered_dataframe(engineered)
    assert report.is_valid is True
