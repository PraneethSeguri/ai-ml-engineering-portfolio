"""
Feature engineering for the classical ML pipeline project.

Keeps things simple and honest for a Day-1 project: standardize numeric
features (zero mean, unit variance) using statistics fit *only* on the
training set, then apply the same transform to val/test. This is the
classic "no leakage" rule — fitting the scaler on the full dataset is a
common beginner mistake that silently inflates reported accuracy.
"""
from __future__ import annotations

import pandas as pd
from sklearn.preprocessing import StandardScaler


def fit_scaler(X_train: pd.DataFrame) -> StandardScaler:
    scaler = StandardScaler()
    scaler.fit(X_train)
    return scaler


def transform(scaler: StandardScaler, X: pd.DataFrame) -> pd.DataFrame:
    if X.empty:
        return X.copy()
    transformed = scaler.transform(X)
    return pd.DataFrame(transformed, columns=X.columns, index=X.index)


def add_engineered_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add a couple of simple, interpretable derived ratio features.

    These are computed from raw (pre-scaling) columns and are meant to
    illustrate feature engineering, not to be state-of-the-art: a
    worst-to-mean ratio for radius and area, which can highlight how
    irregular/extreme the largest regions of a cell nucleus are relative
    to its average.
    """
    out = df.copy()
    if "worst radius" in out.columns and "mean radius" in out.columns:
        out["radius_worst_to_mean_ratio"] = out["worst radius"] / out["mean radius"]
    if "worst area" in out.columns and "mean area" in out.columns:
        out["area_worst_to_mean_ratio"] = out["worst area"] / out["mean area"]
    return out
