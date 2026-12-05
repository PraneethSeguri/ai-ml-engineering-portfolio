"""
Smoke test for model persistence.

Everything else in this suite tests models in-memory, right after training.
That's not quite the same claim as "the saved model on disk actually works" —
loading a joblib file in a brand-new process is a different code path (no
shared Python objects, no accidental reliance on in-memory state) and is
exactly what a real deployment would do. This test closes that gap: it runs
the full pipeline, reloads the model it wrote to disk, and checks the
reloaded model's predictions match the in-memory model's predictions
exactly on the held-out test set.
"""
from __future__ import annotations

import joblib
import numpy as np

from src import data as data_mod
from src import features as features_mod
from src import train as train_mod
from src import pipeline


def test_saved_model_reloads_and_matches_in_memory_predictions():
    # Run the real pipeline so a model file actually gets written to disk,
    # the same way the daily automation does it.
    report = pipeline.run_pipeline(random_state=42)
    best_name = report["best_model"]

    model_path = pipeline.PROJECT_ROOT / "models" / f"{best_name}.joblib"
    assert model_path.exists(), f"expected saved model at {model_path}"

    # Rebuild the same in-memory model + scaler independently so we have a
    # ground truth to compare the reloaded artifact against.
    df = data_mod.load_raw_dataframe()
    df = features_mod.add_engineered_features(df)
    splits = data_mod.split_dataset(df, target_col="diagnosis", random_state=42)

    scaler = features_mod.fit_scaler(splits["X_train"])
    X_train = features_mod.transform(scaler, splits["X_train"])
    X_test = features_mod.transform(scaler, splits["X_test"])

    trained_models = {m.name: m.model for m in train_mod.train_all(X_train, splits["y_train"])}
    in_memory_model = trained_models[best_name]
    in_memory_preds = in_memory_model.predict(X_test)

    # Now load exactly what was written to disk and use *its own* bundled
    # scaler (not the one we just refit above) to prove the saved artifact
    # is fully self-contained and reproducible on its own.
    bundle = joblib.load(model_path)
    loaded_model = bundle["model"]
    loaded_scaler = bundle["scaler"]

    X_test_via_loaded_scaler = features_mod.transform(loaded_scaler, splits["X_test"])
    loaded_preds = loaded_model.predict(X_test_via_loaded_scaler)

    assert np.array_equal(loaded_preds, in_memory_preds), (
        "reloaded model's predictions diverged from the in-memory model's "
        "predictions on the same held-out test set"
    )

    # And a basic sanity check: predictions aren't degenerate (not all one class).
    assert len(set(loaded_preds.tolist())) > 1
