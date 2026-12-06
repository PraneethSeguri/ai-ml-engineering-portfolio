"""
Model training for the classical ML pipeline project.

Trains and compares two classical models (Logistic Regression and Random
Forest) on the breast cancer dataset, so the project demonstrates: a linear
baseline, a non-linear ensemble, and an honest comparison between them
rather than just picking one model and declaring victory.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression


@dataclass
class TrainedModel:
    name: str
    model: object


def train_logistic_regression(
    X_train: pd.DataFrame, y_train: pd.Series, random_state: int = 42
) -> TrainedModel:
    model = LogisticRegression(max_iter=5000, random_state=random_state)
    model.fit(X_train, y_train)
    return TrainedModel(name="logistic_regression", model=model)


def train_random_forest(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    n_estimators: int = 200,
    random_state: int = 42,
) -> TrainedModel:
    model = RandomForestClassifier(
        n_estimators=n_estimators,
        random_state=random_state,
        n_jobs=-1,
    )
    model.fit(X_train, y_train)
    return TrainedModel(name="random_forest", model=model)


def train_all(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    rf_n_estimators: int = 200,
    random_state: int = 42,
) -> list[TrainedModel]:
    return [
        train_logistic_regression(X_train, y_train, random_state=random_state),
        train_random_forest(
            X_train, y_train, n_estimators=rf_n_estimators, random_state=random_state
        ),
    ]
