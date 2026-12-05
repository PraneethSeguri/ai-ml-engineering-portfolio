"""
Data loading and splitting for the classical ML pipeline project.

Uses the Breast Cancer Wisconsin (Diagnostic) dataset, which ships built into
scikit-learn (no download, no network, no API key needed — genuinely free).
Task: binary classification (malignant vs. benign) from 30 numeric features
computed from digitized images of breast mass fine needle aspirates (FNA).
"""
from __future__ import annotations

import pandas as pd
from sklearn.datasets import load_breast_cancer
from sklearn.model_selection import train_test_split


def load_raw_dataframe() -> pd.DataFrame:
    """Load the full dataset (features + target) as a single DataFrame."""
    bunch = load_breast_cancer(as_frame=True)
    df = bunch.frame.copy()
    # sklearn names the target column "target"; make it explicit and keep
    # the human-readable class names around for reporting.
    df = df.rename(columns={"target": "diagnosis"})
    return df


def get_target_names() -> list[str]:
    bunch = load_breast_cancer()
    # 0 -> malignant, 1 -> benign in sklearn's encoding
    return list(bunch.target_names)


def split_dataset(
    df: pd.DataFrame,
    target_col: str = "diagnosis",
    test_size: float = 0.2,
    val_size: float = 0.1,
    random_state: int = 42,
):
    """Split into train/val/test sets with stratification on the target.

    Returns a dict of DataFrames/Series: X_train, X_val, X_test, y_train,
    y_val, y_test. val_size is a fraction of the *original* dataset, not of
    the remaining train portion, so the three splits sum to 1.0.
    """
    if not 0 < test_size < 1:
        raise ValueError("test_size must be between 0 and 1")
    if not 0 <= val_size < 1:
        raise ValueError("val_size must be between 0 and 1")
    if test_size + val_size >= 1:
        raise ValueError("test_size + val_size must be < 1")

    X = df.drop(columns=[target_col])
    y = df[target_col]

    X_trainval, X_test, y_trainval, y_test = train_test_split(
        X, y, test_size=test_size, stratify=y, random_state=random_state
    )

    if val_size == 0:
        return {
            "X_train": X_trainval,
            "X_val": X_trainval.iloc[0:0],
            "X_test": X_test,
            "y_train": y_trainval,
            "y_val": y_trainval.iloc[0:0],
            "y_test": y_test,
        }

    # val_size is a fraction of the original dataset; convert to a fraction
    # of the remaining train+val portion.
    relative_val_size = val_size / (1 - test_size)
    X_train, X_val, y_train, y_val = train_test_split(
        X_trainval,
        y_trainval,
        test_size=relative_val_size,
        stratify=y_trainval,
        random_state=random_state,
    )

    return {
        "X_train": X_train,
        "X_val": X_val,
        "X_test": X_test,
        "y_train": y_train,
        "y_val": y_val,
        "y_test": y_test,
    }
