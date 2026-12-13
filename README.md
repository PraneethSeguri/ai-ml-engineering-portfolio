# AI/ML Engineering Portfolio

This repository is the permanent, persistent workspace for a 60-day practical AI/ML
engineering program. A scheduled Claude task runs here every day, picks up exactly where
the previous day left off (via this repo's git history), builds and tests a real piece of
work, and commits + pushes it here.

## How this repo is organized

- `ROADMAP.md` — the day-by-day / milestone plan. Updated as scope evolves.
- `PROGRESS.md` — a dated log, one entry per day: what was built, real test output,
  git commit hash, and any blockers that need the human owner's action.
- `LEARNING_VERIFICATION.md` — tracks which concepts/skills have actually been
  hands-on verified by the human owner (not just built by Claude).
- `REFERENCES.md` — links and notes worth keeping (papers, docs, tutorials).
- `projects/` — one subfolder per project, each with its own code, tests, and README.
- `scripts/` — repo-wide tooling that isn't scoped to one project, starting with
  Milestone 13's `check.sh` CI-style local check (see `scripts/README.md`).
- `pyproject.toml` — repo-wide `ruff` lint configuration (Milestone 13), shared by
  every project under `projects/*/` and by `scripts/` itself.

## Projects so far (Phase 1, Milestones 1–15)

- `projects/01-classical-ml-pipeline/` — the Phase 1 flagship: a trained
  classical-ML model (breast-cancer classification) served behind a Flask
  API with rate limiting, body-size limits, structured JSON logging,
  experiment tracking, hyperparameter search, and data validation — see its
  **Milestone 15 "Phase 1 capstone"** section for how all of those pieces
  are tied together and integration-tested as one system.
- `projects/02-embeddings-semantic-search/` — local sentence embeddings
  (TF-IDF + SVD) with tested similarity properties.
- `projects/03-semantic-search-engine/` — a from-scratch vector index +
  semantic search engine built on Project 02's embeddings.
- `projects/04-aws-s3-storage-workflow/` — an S3-shaped storage workflow
  (emulated, boto3-style client) for Project 01's model artifacts.
- `projects/05-gcp-storage-workflow/` — the GCS-shaped equivalent
  (emulated, real generation-based versioning semantics).

## Projects so far (Phase 2, Applied NLP / RAG / Vector DBs, Milestones 16–19)

- `projects/06-document-ingestion-chunking/` — a real, original 5-document
  corpus plus a document loader and two chunking strategies (fixed-size and
  sentence-aware), tested for boundary correctness and metadata
  preservation.
- `projects/07-vector-db-chunks/` — a persistent, Chroma-shaped vector
  database (SQLite-backed) indexing Milestone 16's chunks, with a real
  16-query hand-labeled evaluation set and real precision/recall/MRR
  metrics.
- `projects/08-local-llm-generation/` — a from-scratch n-gram language
  model plus a context-grounded extractive answer generator (the backend
  actually used for RAG answers, with the generative/extractive trade-off
  documented honestly), behind a swappable `LLMClient` interface.
- `projects/09-rag-pipeline/` — Milestone 19: wires Milestones 17 and 18
  into one stateful, end-to-end-tested `RagPipeline`, served behind a real
  Flask API (`/health`, `/query`).

## Status

Restarted on 2026-12-04 with a clean, empty repository (no prior project files existed
anywhere recoverable — see PROGRESS.md for details). Every entry in PROGRESS.md from this
point on reflects real, verified work: tests that were actually run, not assumed.

## Automation

A daily scheduled task (7:13 AM America/Chicago) does the following, unattended:
1. Clones/pulls this repo fresh.
2. Reads `PROGRESS.md` and `ROADMAP.md` to find the next unblocked task.
3. Builds, tests, and documents it for real.
4. Commits and pushes the verified work back to this repo.
5. Sends a daily progress report with commit links and actual test results.

See `PROGRESS.md` for the daily log.

## Local CI-style check

Run `./scripts/check.sh` from the repo root to lint, test, and secret-scan every
project in one command — see `scripts/README.md` for details, or just run it:

```
$ ./scripts/check.sh
Running CI-style checks over 5 project(s)...
...
ci_check: all checks passed.
```
