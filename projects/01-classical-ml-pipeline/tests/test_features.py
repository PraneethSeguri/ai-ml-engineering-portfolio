import numpy as np
import pandas as pd

from src import data as data_mod
from src import features as features_mod


def test_scaler_fit_on_train_only_produces_zero_mean_unit_var_on_train():
    df = data_mod.load_raw_dataframe()
    splits = data_mod.split_dataset(df, random_state=42)

    scaler = features_mod.fit_scaler(splits["X_train"])
    X_train_scaled = features_mod.transform(scaler, splits["X_train"])

    means = X_train_scaled.mean().abs()
    stds = X_train_scaled.std(ddof=0)

    assert (means < 1e-8).all()
    assert np.allclose(stds, 1.0, atol=1e-6)


def test_scaler_does_not_leak_test_statistics():
    df = data_mod.load_raw_dataframe()
    splits = data_mod.split_dataset(df, random_state=42)

    scaler_train_only = features_mod.fit_scaler(splits["X_train"])

    # Fit a second scaler on train+test combined to show the statistics
    # actually differ — proving fit_scaler is not accidentally using all data.
    combined = pd.concat([splits["X_train"], splits["X_test"]])
    scaler_combined = features_mod.fit_scaler(combined)

    # At least one feature's mean_ should differ meaningfully between the two
    diffs = np.abs(scaler_train_only.mean_ - scaler_combined.mean_)
    assert diffs.max() > 1e-6


def test_transform_handles_empty_dataframe():
    df = data_mod.load_raw_dataframe()
    splits = data_mod.split_dataset(df, val_size=0.0, random_state=42)
    scaler = features_mod.fit_scaler(splits["X_train"])

    empty_result = features_mod.transform(scaler, splits["X_val"])
    assert empty_result.empty


def test_add_engineered_features_creates_ratio_columns():
    df = data_mod.load_raw_dataframe()
    out = features_mod.add_engineered_features(df)

    assert "radius_worst_to_mean_ratio" in out.columns
    assert "area_worst_to_mean_ratio" in out.columns
    # ratio should be >= 1 since "worst" is defined as the mean of the
    # largest values, so it should never be smaller than the overall mean
    assert (out["radius_worst_to_mean_ratio"] >= 1.0).all()
    assert (out["area_worst_to_mean_ratio"] >= 1.0).all()
