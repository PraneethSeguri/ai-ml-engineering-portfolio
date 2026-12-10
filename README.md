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
