import pandas as pd

from src import data as data_mod
from src import features as features_mod
from src import train as train_mod
from src import evaluate as evaluate_mod


def _prepared_splits():
    df = data_mod.load_raw_dataframe()
    splits = data_mod.split_dataset(df, random_state=42)
    scaler = features_mod.fit_scaler(splits["X_train"])
    X_train = features_mod.transform(scaler, splits["X_train"])
    X_test = features_mod.transform(scaler, splits["X_test"])
    return X_train, splits["y_train"], X_test, splits["y_test"]


def test_train_logistic_regression_fits_and_predicts():
    X_train, y_train, X_test, y_test = _prepared_splits()
    trained = train_mod.train_logistic_regression(X_train, y_train)

    assert trained.name == "logistic_regression"
    preds = trained.model.predict(X_test)
    assert len(preds) == len(y_test)
    assert set(preds).issubset({0, 1})


def test_train_random_forest_fits_and_predicts():
    X_train, y_train, X_test, y_test = _prepared_splits()
    trained = train_mod.train_random_forest(X_train, y_train, n_estimators=50)

    assert trained.name == "random_forest"
    preds = trained.model.predict(X_test)
    assert len(preds) == len(y_test)
    assert set(preds).issubset({0, 1})


def test_train_all_returns_both_models():
    X_train, y_train, _, _ = _prepared_splits()
    models = train_mod.train_all(X_train, y_train)
    names = {m.name for m in models}
    assert names == {"logistic_regression", "random_forest"}


def test_evaluate_model_returns_sane_metrics_above_chance():
    X_train, y_train, X_test, y_test = _prepared_splits()
    trained = train_mod.train_logistic_regression(X_train, y_train)
    result = evaluate_mod.evaluate_model(
        trained.name, trained.model, X_test, y_test
    )

    # This is a well-separated, easy dataset; a working pipeline should
    # clear simple sanity thresholds well above random guessing (0.5 AUC).
    assert 0.0 <= result.accuracy <= 1.0
    assert 0.0 <= result.precision <= 1.0
    assert 0.0 <= result.recall <= 1.0
    assert 0.0 <= result.f1 <= 1.0
    assert result.roc_auc > 0.9
    assert result.accuracy > 0.85

    cm = result.confusion_matrix
    assert len(cm) == 2 and len(cm[0]) == 2
    assert sum(sum(row) for row in cm) == len(y_test)


def test_evaluate_result_to_dict_roundtrips_types():
    X_train, y_train, X_test, y_test = _prepared_splits()
    trained = train_mod.train_random_forest(X_train, y_train, n_estimators=50)
    result = evaluate_mod.evaluate_model(trained.name, trained.model, X_test, y_test)
    d = result.to_dict()

    assert d["model_name"] == "random_forest"
    assert isinstance(d["accuracy"], float)
    assert isinstance(d["confusion_matrix"], list)
