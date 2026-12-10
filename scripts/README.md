# CI-style local check (Milestone 13)

## What this is, in plain language

Real engineering teams don't just write code and hope it works — before any
change is allowed to merge, an automated pipeline ("CI", for Continuous
Integration) runs three kinds of checks on it automatically: does the style
follow the team's conventions (**lint**), does the code actually behave
correctly (**tests**), and did anyone accidentally commit a password or API
key (**secret scan**)? Normally this runs on a service like GitHub Actions
every time code is pushed.

This repo isn't connected to GitHub Actions yet, so Milestone 13 builds the
*same three checks* as one local command, `scripts/check.sh`, that already
works today and can be wired into a real CI workflow later with zero code
changes — it would just call this same script.

```
$ ./scripts/check.sh
Running CI-style checks over 5 project(s)...

========================================================================
SUMMARY
========================================================================
[PASS] 01-classical-ml-pipeline: lint           ( 0.01s)  clean
[PASS] 01-classical-ml-pipeline: tests          (19.69s)  87 passed in 19.42s
[PASS] 02-embeddings-semantic-search: lint      ( 0.01s)  clean
[PASS] 02-embeddings-semantic-search: tests     ( 1.00s)  12 passed in 1.00s
[PASS] 03-semantic-search-engine: lint          ( 0.01s)  clean
[PASS] 03-semantic-search-engine: tests         ( 1.20s)  21 passed in 1.20s
[PASS] 04-aws-s3-storage-workflow: lint         ( 0.01s)  clean
[PASS] 04-aws-s3-storage-workflow: tests        ( 6.52s)  47 passed in 6.52s
[PASS] 05-gcp-storage-workflow: lint            ( 0.01s)  clean
[PASS] 05-gcp-storage-workflow: tests           ( 9.26s)  55 passed in 9.26s
[PASS] repo: secret scan                        ( 0.04s)  clean -- no credential-shaped strings found

ci_check: all checks passed.
```

## Architecture

```mermaid
flowchart TD
    A["scripts/check.sh\n(bash entrypoint)"] --> B["scripts/ci_check.py\n(orchestrator)"]
    B --> C{"discover projects/*/\nwith a tests/ dir"}
    C --> D1["01-classical-ml-pipeline"]
    C --> D2["02-embeddings-semantic-search"]
    C --> D3["03-semantic-search-engine"]
    C --> D4["04-aws-s3-storage-workflow"]
    C --> D5["05-gcp-storage-workflow"]

    D1 --> L1["ruff check .\n(lint, per pyproject.toml)"]
    D1 --> T1["python3 -m pytest tests/ -q"]
    D2 --> L2[ruff check .]
    D2 --> T2[pytest tests/]
    D3 --> L3[ruff check .]
    D3 --> T3[pytest tests/]
    D4 --> L4[ruff check .]
    D4 --> T4[pytest tests/]
    D5 --> L5[ruff check .]
    D5 --> T5[pytest tests/]

    B --> S["scripts/secret_scan.py\nscan_repo(REPO_ROOT)"]
    S --> G["git ls-files\n--cached --others --exclude-standard"]
    G --> R["regex patterns:\nAWS keys, private keys,\nGitHub/Slack tokens,\ngeneric api_key/password"]

    L1 & T1 & L2 & T2 & L3 & T3 & L4 & T4 & L5 & T5 & S --> SUM["summary table\n+ exit code 0/1"]
```

## Implementation guide

### Running it

```bash
cd /path/to/ai-ml-engineering-portfolio
./scripts/check.sh          # quiet: only failing steps print their full output
./scripts/check.sh -v       # verbose: every step's full output is printed
echo $?                     # 0 if everything passed, 1 if anything failed
```

Running its own test suite (the secret scanner's unit tests):

```bash
cd /path/to/ai-ml-engineering-portfolio
python3 -m pytest scripts/tests/ -v
```

### What each piece does

- **`scripts/check.sh`** — a thin bash entrypoint. `cd`s to the repo root
  (so it works no matter where you invoke it from) and execs
  `scripts/ci_check.py`.
- **`scripts/ci_check.py`** — the orchestrator. Auto-discovers every project
  under `projects/*/` that has a `tests/` directory (so a new Milestone's
  project is picked up automatically, with no edits to this file), then for
  each one runs `ruff check .` and `python3 -m pytest tests/ -q` as real
  subprocesses, captures their real stdout/stderr and exit codes, and prints
  a summary table. Any non-zero exit code anywhere makes the whole script
  exit 1.
- **`scripts/secret_scan.py`** — a small, dependency-free regex-based
  credential scanner (see its own module docstring for why it's hand-rolled
  instead of `bandit`/`detect-secrets`/`gitleaks`: none of those are
  installable in this environment's offline network allowlist). It scans
  every file `git ls-files --cached --others --exclude-standard` reports —
  i.e. every already-committed file *and* every new file sitting in the
  working tree that isn't `.gitignore`d — against patterns for AWS access
  key IDs, PEM private-key blocks, GitHub/Slack tokens, and generic
  `api_key`/`password`-shaped assignments (with a placeholder-value filter so
  documented-but-unset credentials like `password = "changeme"` aren't
  flagged).
- **`pyproject.toml`** (repo root) — the shared `ruff` configuration every
  project's lint step uses (`select = ["E", "F", "I", "S", "UP"]`, with
  `S101` — bare `assert` — ignored inside `tests/`, since that's pytest's own
  idiom). Introducing one shared config instead of a per-project copy was a
  deliberate design decision: a new project automatically gets the same
  rules, and tightening or loosening a rule repo-wide is a one-line change
  instead of five.

### Key design decisions and trade-offs

- **ruff instead of flake8 for lint, and ruff's S-rules instead of real
  `bandit` for security.** Both `flake8` and `black` are also installed in
  this environment, but `ruff` subsumes flake8's pyflakes/pycodestyle checks,
  adds import sorting and pyupgrade, and — critically for this milestone's
  "basic security/secret-scan" requirement — ships a maintained
  reimplementation of `bandit`'s rule set as its `S` rules. `bandit` itself
  is not installable here (no PyPI access), so using ruff's `S` rules is a
  real security-linting capability, not a token gesture. Trade-off: ruff's
  `S` rules are necessarily a port, not the original project, so a rule
  numbering or exact-detection difference from real bandit is possible in
  principle; this is documented rather than silently assumed equivalent.
- **A second, broader secret scanner on top of ruff's S-rules, not instead
  of them.** Ruff's `S105`/`S106`/`S107` only catch hardcoded-password-shaped
  *keyword arguments* in specific call positions — not a `.env`-style
  `API_KEY=sk-...` line, not a pasted PEM block, not an AWS key sitting in a
  comment or a JSON fixture. `scripts/secret_scan.py` is the layer that
  catches those shapes. Running both together is deliberate defense in
  depth, not redundant.
- **Auto-discovery over a hardcoded project list.** `_discover_projects()`
  looks for any `projects/*/` directory with a `tests/` folder, rather than
  listing `01-classical-ml-pipeline`, `02-...`, etc. by name. This means
  Milestone 14 onward's new projects are checked automatically the first
  time this script runs after they exist, with no risk of someone forgetting
  to add a new project to a hardcoded list.
- **Quiet by default, verbose on request.** A failing step's full `ruff`/
  `pytest` output is always printed (so a CI failure is immediately
  actionable), but a *passing* step's output is suppressed by default to
  keep the common case (everything passes) to one screenful. `-v` opts into
  full output for every step, useful when actively debugging.
- **git-aware file discovery for the secret scanner, not a blind directory
  walk.** Using `git ls-files --cached --others --exclude-standard` means
  the scanner automatically respects `.gitignore` (so it never tries to
  decode, say, a `.joblib` model file or `s3-data/`'s emulated bucket
  contents as text) and still catches a secret in a brand-new, not-yet-
  `git add`ed file — the exact moment a local pre-commit-shaped check should
  catch it, before it's ever committed.
- **Placeholder-value filtering, verified by its own test.** An earlier
  version of the password-assignment pattern flagged this repo's own
  documentation text (e.g. `password = "<your-password>"` in a setup
  README) as a leaked secret. Rather than leave that false positive in (which
  would train people to ignore the scanner's output), `_looks_like_placeholder()`
  filters out angle-bracket placeholders and a fixed list of common
  placeholder words, and `test_ignores_placeholder_passwords` locks in that
  behavior.

## Interview prep

**Q: Why build your own lint/secret-scan setup instead of just using GitHub
Actions?**
A: GitHub Actions wasn't connected for this repo yet when this milestone was
built, but a CI pipeline shouldn't *be* a GitHub Actions YAML file with logic
baked into it — the YAML should just invoke a script that already works
locally. That's what I did: `ci_check.py` runs today from a terminal, and the
day this repo gets a GitHub Actions workflow, that workflow's only job is to
call `scripts/check.sh` and check its exit code. No logic duplication, no
"well it works in CI but not locally" drift.

**Q: `bandit` is the standard Python security linter — why didn't you just
use it?**
A: I checked first, and it wasn't installable in this environment (no PyPI
access). Rather than skip the security-scan requirement or fake it, I used
`ruff`'s `S` rule set, which is a real, maintained reimplementation of
bandit's checks already bundled into a tool that was installed. Then I added
a second, narrower regex-based scanner specifically for credential *shapes*
ruff's rules don't cover, like AWS key IDs or PEM blocks. I'd rather combine
two real, working layers than one idealized tool I can't actually run.

**Q: How do you keep a secret scanner from being useless noise that everyone
learns to ignore?**
A: Two things, both actually implemented and tested here: precise patterns
(an AWS key regex requires the real `AKIA`/`ASIA` prefix and exact length,
not just "any long string"), and a placeholder filter so documented example
values like `password = "changeme"` don't trip it. I also have a test
(`test_scanning_the_real_repo_is_clean`) that runs the scanner against this
actual repository's real files, not a mock — so I know today, concretely,
that it's not currently crying wolf on anything real here.

**Q: What would you change if this needed to scale to a much bigger
monorepo?**
A: The current design re-lints and re-tests every project on every run,
which is fine at five small projects (total runtime here is under a minute)
but wouldn't scale to hundreds. The real fix is incremental checking — only
re-run lint/tests for projects whose files actually changed since the last
green run (`git diff --name-only` against a baseline commit), which is
exactly what tools like `nx` or `turborepo` do for this reason. I didn't
build that here because it's not needed yet at this repo's size, but I'd
want it before this pattern scaled much further.

**Q: Your test suite proves the scanner fires on fake secrets. How do you
know it won't also fire constantly on real code and become a nuisance?**
A: That's exactly what `test_scanning_the_real_repo_is_clean` checks — it
isn't a unit test against synthetic strings, it calls `scan_repo()` on this
real, actual repository on disk and asserts zero findings. If a future
commit ever adds something that pattern-matches as a credential, that test
starts failing for real, which is the signal I want; I don't have to trust
my own intuition about whether the patterns are well-calibrated, I can run
them against the real corpus I already have.

**Q: Why ignore `E501` (line-too-long) in the lint config?**
A: Because no auto-formatter runs as part of this check (I didn't wire in
`black` or `ruff format`), so enforcing a hard line-length limit without the
ability to actually reflow long lines would just produce `# noqa: E501`
comments scattered everywhere — noise that defeats the point of a lint
check, which is to surface real problems, not generate busywork. Every other
correctness and security rule still runs at full strength; this was a
deliberate, documented trade-off, not an oversight.
