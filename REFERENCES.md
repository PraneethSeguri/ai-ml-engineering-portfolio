# References

Links, papers, docs, and notes worth keeping, added as they come up during the daily
work.

## 2026-12-04 — Project 01 (classical ML pipeline)

- [Breast Cancer Wisconsin (Diagnostic) dataset — scikit-learn docs](https://scikit-learn.org/stable/datasets/toy_dataset.html#breast-cancer-wisconsin-diagnostic-dataset) —
  the dataset used; ships built into scikit-learn (`sklearn.datasets.load_breast_cancer`),
  so it's genuinely free/local with no download or API key.
- [scikit-learn `train_test_split` — stratify parameter](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.train_test_split.html) —
  used to keep class balance consistent across train/val/test splits.
- [scikit-learn `StandardScaler`](https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.StandardScaler.html) —
  why you must `fit` only on training data (data leakage otherwise); this project has a
  dedicated test (`test_scaler_does_not_leak_test_statistics`) proving it.
- [ROC-AUC vs. accuracy for imbalanced-ish classification](https://scikit-learn.org/stable/modules/model_evaluation.html#roc-metrics) —
  why the pipeline picks the "best" model by ROC-AUC rather than raw accuracy.

## 2026-12-04 (PM) — Milestone 3 (model serving)

- [Flask quickstart](https://flask.palletsprojects.com/en/stable/quickstart/) —
  framework used to build `service/app.py` (substituted for FastAPI, which could not be
  installed in this network-restricted environment; see the project README for why).
- [Flask testing / `test_client()`](https://flask.palletsprojects.com/en/stable/testing/) —
  how `tests/test_service.py` drives the API in-process with no real socket.
- [Pydantic v2 validators (`field_validator`, `Field(alias=...)`)](https://docs.pydantic.dev/latest/concepts/validators/) —
  used for strict request validation (required fields, non-negative/finite checks,
  rejecting unknown fields) in `service/schemas.py`.
- ["Training-serving skew"](https://developers.google.com/machine-learning/guides/rules-of-ml#rule_37_measure_trainserving_skew) —
  the real-world failure mode `service/app.py` avoids by reusing
  `src/features.py:add_engineered_features` instead of reimplementing it.

## 2026-12-05 (AM) — Milestone 4 (Docker containerization)

- [Dockerfile reference — `ARG`, `HEALTHCHECK`, `WORKDIR`](https://docs.docker.com/reference/dockerfile/) —
  used for the `ARG BASE_IMAGE=python:3.13-slim` pattern and the container-level
  `HEALTHCHECK` that polls `GET /health`.
- [Docker — running the daemon manually / `dockerd` flags](https://docs.docker.com/engine/daemon/) —
  `--iptables=false` and the daemon startup sequence, needed because this sandbox's
  init-script path (`service docker start`) fails on an unprivileged `ulimit` call.
- [`docker import`](https://docs.docker.com/reference/cli/docker/image/import/) —
  how `portfolio-base:sandbox` was built from a plain tarball instead of a registry
  pull, used only as a sandbox-local substitute base (the project's real `Dockerfile`
  defaults to the public `python:3.13-slim` image).
- [Python `-m` module execution vs. running a script directly](https://docs.python.org/3/using/cmdline.html#cmdoption-m) —
  why `CMD ["python3", "-m", "service.wsgi"]` resolves the `service` package import
  inside the container, while `CMD ["python3", "service/wsgi.py"]` does not.
