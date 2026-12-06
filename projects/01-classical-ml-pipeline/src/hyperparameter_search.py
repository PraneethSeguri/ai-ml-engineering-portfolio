"""
Hyperparameter search & cross-validation (Milestone 6).

Milestones 1-5 trained Logistic Regression and Random Forest with
hand-picked, hardcoded hyperparameters (defaults, or a single
`rf_n_estimators` value threaded through from Milestone 5). This module adds
a real `GridSearchCV` + k-fold cross-validation search over a small,
documented hyperparameter grid for each model, so the project can report an
honest "before vs. after" metric change rather than just asserting that
tuning would help.

Leakage discipline: unlike `src/pipeline.py` (which fits `StandardScaler` once
on the full training split and reuses it for every model), hyperparameter
search here wraps the scaler *inside* an sklearn `Pipeline` together with the
classifier. That matters because cross-validation repeatedly re-splits the
training set into CV-train/CV-validation folds internally; if the scaler were
fit once outside the CV loop, each fold's "validation" half would have
already leaked its own statistics into the scaler, inflating the reported CV
score. `GridSearchCV` with a `Pipeline` refits the scaler fresh inside every
fold, which is the correct, leakage-free way to tune hyperparameters with
cross-validation. The functions in this module therefore take **raw
(unscaled, but feature-engineered)** `X_train`/`X_test` DataFrames, not the
pre-scaled features `src/pipeline.py` passes to `train_all`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from . import evaluate as evaluate_mod

# Small, documented, intentionally modest grids: wide enough to show a real
# effect on this dataset without taking minutes to run in CI or in this
# sandbox. `clf__` prefixes are required because the grid is applied to a
# `Pipeline` step named "clf" (see `_build_pipeline`).
LOGISTIC_REGRESSION_PARAM_GRID: dict[str, list[Any]] = {
    # L2 (the sklearn default) and "lbfgs" (also the default solver) are left
    # implicit rather than passed explicitly: as of scikit-learn 1.8,
    # LogisticRegression(penalty=...) is deprecated in favor of `l1_ratio`,
    # and pinning the already-default solver added nothing to the search.
    "clf__C": [0.01, 0.1, 1.0, 10.0, 100.0],
}

RANDOM_FOREST_PARAM_GRID: dict[str, list[Any]] = {
    "clf__n_estimators": [50, 200, 400],
    "clf__max_depth": [None, 5, 10],
    "clf__min_samples_split": [2, 5],
}


@dataclass
class SearchResult:
    model_name: str
    best_params: dict[str, Any]
    best_cv_roc_auc: float
    cv_folds: int
    n_candidates_tried: int
    test_metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name,
            "best_params": self.best_params,
            "best_cv_roc_auc": self.best_cv_roc_auc,
            "cv_folds": self.cv_folds,
            "n_candidates_tried": self.n_candidates_tried,
            "test_metrics": self.test_metrics,
        }


def _build_pipeline(estimator) -> Pipeline:
    """A scaler + classifier pipeline so CV folds never leak scaling stats."""
    return Pipeline([("scaler", StandardScaler()), ("clf", estimator)])


def _run_grid_search(
    model_name: str,
    estimator,
    param_grid: dict[str, list[Any]],
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    cv: int,
    random_state: int,
) -> SearchResult:
    pipeline = _build_pipeline(estimator)
    cv_splitter = StratifiedKFold(n_splits=cv, shuffle=True, random_state=random_state)
    search = GridSearchCV(
        pipeline,
        param_grid=param_grid,
        scoring="roc_auc",
        cv=cv_splitter,
        n_jobs=-1,
        refit=True,
    )
    search.fit(X_train, y_train)

    # best_estimator_ is the whole Pipeline (scaler refit on all of X_train,
    # then the tuned classifier on top), so it takes raw X_test directly.
    eval_result = evaluate_mod.evaluate_model(model_name, search.best_estimator_, X_test, y_test)

    return SearchResult(
        model_name=model_name,
        best_params={k: v for k, v in search.best_params_.items()},
        best_cv_roc_auc=float(search.best_score_),
        cv_folds=cv,
        n_candidates_tried=len(search.cv_results_["params"]),
        test_metrics=eval_result.to_dict(),
    )


def search_logistic_regression(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    cv: int = 5,
    random_state: int = 42,
    param_grid: Optional[dict[str, list[Any]]] = None,
) -> SearchResult:
    return _run_grid_search(
        model_name="logistic_regression",
        estimator=LogisticRegression(max_iter=5000, random_state=random_state),
        param_grid=param_grid or LOGISTIC_REGRESSION_PARAM_GRID,
        X_train=X_train,
        y_train=y_train,
        X_test=X_test,
        y_test=y_test,
        cv=cv,
        random_state=random_state,
    )


def search_random_forest(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    cv: int = 5,
    random_state: int = 42,
    param_grid: Optional[dict[str, list[Any]]] = None,
) -> SearchResult:
    return _run_grid_search(
        model_name="random_forest",
        estimator=RandomForestClassifier(random_state=random_state, n_jobs=-1),
        param_grid=param_grid or RANDOM_FOREST_PARAM_GRID,
        X_train=X_train,
        y_train=y_train,
        X_test=X_test,
        y_test=y_test,
        cv=cv,
        random_state=random_state,
    )


def run_hyperparameter_search(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    cv: int = 5,
    random_state: int = 42,
) -> dict[str, dict[str, Any]]:
    """Grid-search both project models and return both results, keyed by name."""
    lr_result = search_logistic_regression(
        X_train, y_train, X_test, y_test, cv=cv, random_state=random_state
    )
    rf_result = search_random_forest(
        X_train, y_train, X_test, y_test, cv=cv, random_state=random_state
    )
    return {
        "logistic_regression": lr_result.to_dict(),
        "random_forest": rf_result.to_dict(),
    }
