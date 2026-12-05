import json
from pathlib import Path

from src import pipeline


def test_run_pipeline_end_to_end_and_writes_artifacts(tmp_path, monkeypatch):
    report = pipeline.run_pipeline(random_state=42)

    # structural checks on the report
    assert report["n_samples"] == 569
    assert report["train_size"] + report["val_size"] + report["test_size"] == 569
    assert len(report["results"]) == 2
    model_names = {r["model_name"] for r in report["results"]}
    assert model_names == {"logistic_regression", "random_forest"}
    assert report["best_model"] in model_names

    # every model must beat simple-chance thresholds on this easy dataset
    for r in report["results"]:
        assert r["roc_auc"] > 0.9, f"{r['model_name']} roc_auc too low: {r['roc_auc']}"
        assert r["accuracy"] > 0.85, f"{r['model_name']} accuracy too low: {r['accuracy']}"

    # artifacts actually written to disk
    results_path = pipeline.PROJECT_ROOT / "reports" / "results.json"
    assert results_path.exists()
    with open(results_path) as f:
        saved = json.load(f)
    assert saved["best_model"] == report["best_model"]

    model_path = pipeline.PROJECT_ROOT / "models" / f"{report['best_model']}.joblib"
    assert model_path.exists()


def test_run_pipeline_is_deterministic_given_fixed_seed():
    report_1 = pipeline.run_pipeline(random_state=123)
    report_2 = pipeline.run_pipeline(random_state=123)

    r1 = {r["model_name"]: r["accuracy"] for r in report_1["results"]}
    r2 = {r["model_name"]: r["accuracy"] for r in report_2["results"]}
    assert r1 == r2
