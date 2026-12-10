"""
A basic, dependency-free secret/credential scanner for Milestone 13's
CI-style local check.

Why hand-rolled instead of a real tool: the standard choice for this job is
`bandit`'s cousin `detect-secrets` or `gitleaks`, or ruff's own
`flake8-bandit`-derived hardcoded-password rules (S105/S106/S107). All three
were checked first:
  - `detect-secrets`/`gitleaks` are not installed and not installable in this
    account's offline network allowlist (same constraint as every prior
    milestone's toolchain substitutions).
  - ruff's S105/S106/S107 rules ARE available and ARE enabled (see
    `pyproject.toml`'s `select = [..., "S", ...]`) and do catch *some* of this
    (hardcoded-password-looking string literals in specific argument
    positions) — but they're deliberately narrow (keyword-argument shaped) and
    won't catch a `.env`-style `API_KEY=sk-...` line, a `-----BEGIN ... KEY-----`
    block pasted into a file, or an AWS access key ID sitting in a comment.

This module is the second, broader layer: a small set of regexes for the
credential *shapes* that most commonly end up committed by accident, run over
every git-tracked (or about-to-be-tracked) text file in the repo. It is not a
replacement for ruff's S-rules — the CI check runs both.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Each pattern is (name, compiled regex, short reason). Patterns are
# deliberately shaped to match real credential formats (fixed prefixes,
# fixed lengths, or well-known PEM headers) rather than "any long string",
# to keep false positives low enough that the check is actually usable.
_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "aws_access_key_id",
        re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"),
        "looks like a real AWS access key ID (AKIA.../ASIA... + 16 chars)",
    ),
    (
        "aws_secret_access_key_assignment",
        re.compile(
            r"(?i)aws_secret_access_key\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{40}['\"]?"
        ),
        "looks like an AWS secret access key assigned as a literal",
    ),
    (
        "private_key_block",
        re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
        "a PEM-format private key block",
    ),
    (
        "github_token",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
        "looks like a real GitHub personal-access/OAuth/app token",
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
        "looks like a real Slack API token",
    ),
    (
        "generic_api_key_assignment",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token)"
            r"\s*[:=]\s*['\"](?P<value>[A-Za-z0-9_\-/+.<>]{20,})['\"]"
        ),
        "a variable named like a credential, assigned a long literal value",
    ),
    (
        "generic_password_assignment",
        re.compile(
            r"(?i)\bpassword\s*[:=]\s*['\"](?P<value>[^'\"\s]{6,})['\"]"
        ),
        "a variable literally named 'password' assigned a non-placeholder value",
    ),
]

# Values that are obviously documentation placeholders, not real secrets --
# applied as a post-filter on the regex's captured value (not baked into the
# regex itself, which keeps the patterns above simple to read). Checked
# case-insensitively.
_PLACEHOLDER_WORDS = {
    "changeme",
    "change_me",
    "password",
    "example",
    "test",
    "xxx",
    "placeholder",
    "your-password",
    "your_password",
    "yourpassword",
    "secret",
    "none",
}


def _looks_like_placeholder(value: str) -> bool:
    stripped = value.strip("<>").strip()
    if stripped.lower() in _PLACEHOLDER_WORDS:
        return True
    # "<anything-like-this>" is the standard docs convention for "fill this
    # in yourself" and should never be flagged as a real leaked credential.
    if value.startswith("<") and value.endswith(">"):
        return True
    return False

# File/dir name fragments never worth scanning: build artifacts, binary model
# files, databases, and this module's own test fixtures (which *intentionally*
# contain fake-but-matching secrets to prove the scanner actually fires).
_SKIP_PATH_FRAGMENTS = (
    "__pycache__",
    ".git/",
    ".pytest_cache",
    "/reports/experiments.db",
    # This file's own test fixtures *intentionally* contain fake-but-
    # correctly-shaped secrets, as literal strings, to prove the scanner
    # actually fires (see test_secret_scan.py's module docstring). Scanning
    # the real repo should not flag its own test suite for doing its job.
    "scripts/tests/test_secret_scan.py",
)
# Known binary extensions we don't even try to decode as text.
_BINARY_SUFFIXES = {".joblib", ".db", ".pyc", ".png", ".jpg", ".jpeg", ".gif", ".pdf"}


@dataclass(frozen=True)
class SecretFinding:
    path: str
    line_number: int
    pattern_name: str
    reason: str
    snippet: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line_number}: [{self.pattern_name}] {self.reason}\n    {self.snippet}"


def _tracked_and_untracked_files(repo_root: Path) -> list[Path]:
    """Every file git would track if committed now: tracked files plus
    untracked-but-not-gitignored ones, minus deleted ones. Deliberately NOT
    just `git ls-files` alone -- a secret added to a new file in the working
    tree (not yet `git add`ed) should still be caught before it ever gets
    committed, which is the whole point of a *local* pre-commit-shaped check.
    """
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    paths = []
    for line in out.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        p = repo_root / line
        if p.is_file():
            paths.append(p)
    return paths


def _is_scannable(path: Path) -> bool:
    rel = str(path)
    if any(frag in rel for frag in _SKIP_PATH_FRAGMENTS):
        return False
    if path.suffix.lower() in _BINARY_SUFFIXES:
        return False
    return True


def scan_text(text: str, rel_path: str) -> list[SecretFinding]:
    """Scan a single file's already-decoded text content. Exposed separately
    from `scan_repo` so tests can exercise pattern-matching behavior directly
    without needing real files/git on disk.
    """
    findings: list[SecretFinding] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for name, pattern, reason in _PATTERNS:
            match = pattern.search(line)
            if match:
                try:
                    value = match.group("value")
                except IndexError:
                    value = None
                if value is not None and _looks_like_placeholder(value):
                    continue
                snippet = line.strip()
                if len(snippet) > 120:
                    snippet = snippet[:117] + "..."
                findings.append(
                    SecretFinding(
                        path=rel_path,
                        line_number=line_number,
                        pattern_name=name,
                        reason=reason,
                        snippet=snippet,
                    )
                )
    return findings


def scan_repo(repo_root: Path | None = None) -> list[SecretFinding]:
    """Scan every git-tracked-or-trackable text file in the repo. Returns an
    empty list when clean (the expected, real result for this repo today).
    """
    root = repo_root or REPO_ROOT
    findings: list[SecretFinding] = []
    for path in _tracked_and_untracked_files(root):
        if not _is_scannable(path):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            # Not a text file (or unreadable) -- not something a credential
            # regex scan over text lines can meaningfully apply to.
            continue
        rel_path = str(path.relative_to(root))
        findings.extend(scan_text(text, rel_path))
    return findings


def main() -> int:
    findings = scan_repo()
    if not findings:
        print("secret-scan: clean -- no credential-shaped strings found.")
        return 0
    print(f"secret-scan: FOUND {len(findings)} possible credential(s):\n")
    for f in findings:
        print(str(f))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
