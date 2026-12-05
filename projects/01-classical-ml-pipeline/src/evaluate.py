"""
Evaluation for the classical ML pipeline project.

Computes standard classification metrics on held-out data. All numbers
reported in PROGRESS.md come directly from running this module (or the
pytest suite that exercises it) — never typed in by hand.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    confusion_matrix,
)


@dataclass
class EvalResult:
    model_name: str
    accuracy: float
    precision: float
    recall: float
    f1: float
    roc_auc: float
    confusion_matrix: list

    def to_dict(self) -> dict:
        return asdict(self)


def evaluate_model(model_name: str, model, X_test: pd.DataFrame, y_test: pd.Series) -> EvalResult:
    y_pred = model.predict(X_test)
    # Most sklearn classifiers expose predict_proba; roc_auc_score needs
    # probability of the positive class (label 1 = "benign" in this dataset).
    if hasattr(model, "predict_proba"):
        y_score = model.predict_proba(X_test)[:, 1]
    else:
        y_score = y_pred

    cm = confusion_matrix(y_test, y_pred).tolist()

    return EvalResult(
        model_name=model_name,
        accuracy=float(accuracy_score(y_test, y_pred)),
        precision=float(precision_score(y_test, y_pred)),
        recall=float(recall_score(y_test, y_pred)),
        f1=float(f1_score(y_test, y_pred)),
        roc_auc=float(roc_auc_score(y_test, y_score)),
        confusion_matrix=cm,
    )
