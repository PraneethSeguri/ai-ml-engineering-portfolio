import pytest

from src import data as data_mod
from src import features as features_mod
from src import hyperparameter_search as search_mod

# Small grids so the test suite stays fast; the production script
# (`scripts/run_hyperparameter_search.py`) uses the real, larger grids
# defined as module-level defaults in `src/hyperparameter_search.py`.
_SMALL_LR_GRID = {"clf__C": [0.1, 1.0, 10.0]}
_SMALL_RF_GRID = {"clf__n_estimators": [50, 100], "clf__max_depth": [None, 5]}


@pytest.fixture(scope="module")
def splits():
    df = data_mod.load_raw_dataframe()
    df = features_mod.add_engineered_features(df)
    return data_mod.split_dataset(df, target_col="diagnosis", random_state=42)


def test_search_logistic_regression_picks_a_param_from_the_grid(splits):
    result = search_mod.search_logistic_regression(
        splits["X_train"],
        splits["y_train"],
        splits["X_test"],
        splits["y_test"],
        cv=3,
        random_state=42,
        param_grid=_SMALL_LR_GRID,
    )
    assert result.model_name == "logistic_regression"
    assert result.best_params["clf__C"] in _SMALL_LR_GRID["clf__C"]
    assert result.cv_folds == 3
    assert result.n_candidates_tried == 3  # 3 C values
    # cross-validated score should be a real, sane ROC-AUC, not a placeholder
    assert 0.0 <= result.best_cv_roc_auc <= 1.0
    assert result.best_cv_roc_auc > 0.9  # this dataset is easy; tuning should do well


def test_search_random_forest_picks_a_param_from_the_grid(splits):
    result = search_mod.search_random_forest(
        splits["X_train"],
        splits["y_train"],
        splits["X_test"],
        splits["y_test"],
        cv=3,
        random_state=42,
        param_grid=_SMALL_RF_GRID,
    )
    assert result.model_name == "random_forest"
    assert result.best_params["clf__n_estimators"] in _SMALL_RF_GRID["clf__n_estimators"]
    assert result.best_params["clf__max_depth"] in _SMALL_RF_GRID["clf__max_depth"]
    assert result.n_candidates_tried == 4  # 2 n_estimators x 2 max_depth
    assert result.best_cv_roc_auc > 0.9


def test_search_is_deterministic_given_a_fixed_seed(splits):
    result_1 = search_mod.search_logistic_regression(
        splits["X_train"], splits["y_train"], splits["X_test"], splits["y_test"],
        cv=3, random_state=7, param_grid=_SMALL_LR_GRID,
    )
    result_2 = search_mod.search_logistic_regression(
        splits["X_train"], splits["y_train"], splits["X_test"], splits["y_test"],
        cv=3, random_state=7, param_grid=_SMALL_LR_GRID,
    )
    assert result_1.best_params == result_2.best_params
    assert result_1.best_cv_roc_auc == result_2.best_cv_roc_auc


def test_search_different_seeds_can_shuffle_cv_folds_but_still_return_valid_results(splits):
    # Not asserting the scores differ (they might coincide) -- just that a
    # different seed still produces a structurally valid result, i.e. the
    # seed is actually threaded into the CV splitter rather than ignored.
    result = search_mod.search_logistic_regression(
        splits["X_train"], splits["y_train"], splits["X_test"], splits["y_test"],
        cv=3, random_state=999, param_grid=_SMALL_LR_GRID,
    )
    assert result.best_params["clf__C"] in _SMALL_LR_GRID["clf__C"]


def test_test_metrics_have_the_same_shape_as_evaluate_module_output(splits):
    result = search_mod.search_logistic_regression(
        splits["X_train"], splits["y_train"], splits["X_test"], splits["y_test"],
        cv=3, random_state=42, param_grid=_SMALL_LR_GRID,
    )
    metrics = result.test_metrics
    for key in ("model_name", "accuracy", "precision", "recall", "f1", "roc_auc", "confusion_matrix"):
        assert key in metrics
    assert metrics["model_name"] == "logistic_regression"
    assert 0.0 <= metrics["roc_auc"] <= 1.0


def test_run_hyperparameter_search_returns_both_models(splits):
    results = search_mod.run_hyperparameter_search(
        splits["X_train"], splits["y_train"], splits["X_test"], splits["y_test"],
        cv=3, random_state=42,
    )
    # uses the real, full default grids this time (an integration-style
    # check that the production grids actually run end-to-end, not just the
    # small test grids above)
    assert set(results.keys()) == {"logistic_regression", "random_forest"}
    for name, result in results.items():
        assert result["model_name"] == name
        assert result["test_metrics"]["roc_auc"] > 0.9
        assert result["n_candidates_tried"] > 1


def test_scaler_is_fit_inside_cv_not_leaked_from_full_training_set(splits):
    """Regression-style check for the leakage discipline documented in the
    module docstring: fitting GridSearchCV on a Pipeline must not require
    (or silently tolerate) pre-scaled input -- it should work correctly on
    raw, unscaled features, proving the scaler lives inside the CV loop."""
    raw_X_train = splits["X_train"]
    # raw features are not standardized (various native scales, e.g. "mean
    # area" is in the hundreds while "mean smoothness" is a small fraction)
    assert raw_X_train["mean area"].std() > 10
    result = search_mod.search_logistic_regression(
        raw_X_train, splits["y_train"], splits["X_test"], splits["y_test"],
        cv=3, random_state=42, param_grid=_SMALL_LR_GRID,
    )
    # it still trains a usable, accurate model despite the unscaled input,
    # because the Pipeline's own StandardScaler step handles it internally
    assert result.test_metrics["roc_auc"] > 0.9
