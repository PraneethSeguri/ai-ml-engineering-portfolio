#!/usr/bin/env bash
# Milestone 13: CI-style local check -- lint + tests + a basic secret scan,
# runnable locally even without GitHub Actions connected. See ci_check.py's
# module docstring for exactly what each step does.
#
# Usage:
#   scripts/check.sh            # quiet: only failing steps print full output
#   scripts/check.sh -v          # verbose: every step's full output is printed
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

exec python3 scripts/ci_check.py "$@"
