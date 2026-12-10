"""
Milestone 13: a CI-style local check -- lint + tests + a basic secret scan,
runnable in one command (`scripts/check.sh`) without any GitHub Actions
connection. Exits non-zero if anything fails, so it can be wired into a real
CI workflow later (Milestone 15's Phase 1 capstone, or whenever GitHub
Actions is connected) with zero changes: this script IS the thing CI would
run, just invoked locally today.

What it actually does, per discovered project under projects/*/:
  1. Lint: `ruff check .` (rules selected in the repo-root pyproject.toml --
     pyflakes/pycodestyle correctness checks, import sorting, pyupgrade, and
     ruff's bandit-derived S-rules).
  2. Tests: `python3 -m pytest tests/ -q`.
Then, once, across the whole repo:
  3. Secret scan: scripts/secret_scan.py over every git-tracked/trackable
     text file.

A project is auto-discovered as anything under `projects/*/` containing a
`tests/` directory, so a new project added by a future milestone is checked
automatically without editing this script.
"""

from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import secret_scan  # noqa: E402 -- must follow the sys.path insert above


@dataclass
class StepResult:
    name: str
    ok: bool
    summary: str
    duration_s: float
    output: str


def _discover_projects(repo_root: Path) -> list[Path]:
    projects_dir = repo_root / "projects"
    if not projects_dir.is_dir():
        return []
    return sorted(
        p for p in projects_dir.iterdir() if p.is_dir() and (p / "tests").is_dir()
    )


def _run(cmd: list[str], cwd: Path) -> tuple[int, str, float]:
    """Run one of this script's own hardcoded commands (`ruff check .` or
    `python3 -m pytest tests/ -q`) in a project directory. `cmd` is always a
    literal list built a few lines above each call site in this file, never
    user/network/file input, so there is no injectable "untrusted input"
    here despite what ruff's S603 flags generically on any `subprocess.run`.
    """
    start = time.monotonic()
    proc = subprocess.run(  # noqa: S603
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=300,
    )
    duration = time.monotonic() - start
    return proc.returncode, proc.stdout + proc.stderr, duration


def _lint_project(project: Path) -> StepResult:
    rc, output, duration = _run(["ruff", "check", "."], cwd=project)
    ok = rc == 0
    summary = "clean" if ok else "lint errors found (see output below)"
    return StepResult(f"{project.name}: lint", ok, summary, duration, output)


def _test_project(project: Path) -> StepResult:
    rc, output, duration = _run(
        [sys.executable, "-m", "pytest", "tests/", "-q"], cwd=project
    )
    ok = rc == 0
    last_line = next(
        (line for line in reversed(output.strip().splitlines()) if line.strip()), ""
    )
    summary = last_line if last_line else ("passed" if ok else "failed")
    return StepResult(f"{project.name}: tests", ok, summary, duration, output)


def _secret_scan(repo_root: Path) -> StepResult:
    start = time.monotonic()
    findings = secret_scan.scan_repo(repo_root)
    duration = time.monotonic() - start
    ok = not findings
    if ok:
        summary = "clean -- no credential-shaped strings found"
        output = summary
    else:
        summary = f"FOUND {len(findings)} possible credential(s)"
        output = "\n".join(str(f) for f in findings)
    return StepResult("repo: secret scan", ok, summary, duration, output)


def main(argv: list[str]) -> int:
    verbose = "-v" in argv or "--verbose" in argv
    projects = _discover_projects(REPO_ROOT)
    if not projects:
        print("ci_check: no projects found under projects/*/ -- nothing to check.")
        return 0

    results: list[StepResult] = []
    print(f"Running CI-style checks over {len(projects)} project(s)...\n")
    for project in projects:
        results.append(_lint_project(project))
        results.append(_test_project(project))
    results.append(_secret_scan(REPO_ROOT))

    print("=" * 72)
    print("SUMMARY")
    print("=" * 72)
    any_failed = False
    for r in results:
        status = "PASS" if r.ok else "FAIL"
        if not r.ok:
            any_failed = True
        print(f"[{status}] {r.name:<40} ({r.duration_s:5.2f}s)  {r.summary}")
        if (not r.ok) or verbose:
            print("-" * 72)
            print(r.output.strip())
            print("-" * 72)

    print()
    if any_failed:
        print("ci_check: FAILED -- see output above for the failing step(s).")
        return 1
    print("ci_check: all checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
