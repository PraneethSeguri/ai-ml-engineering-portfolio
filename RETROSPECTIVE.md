# Program Retrospective

**Milestone 60 of 60 — the final milestone of this program.** Written at the end of the
run, from the repository's own history rather than from memory: every number below comes
from a command run during this session (`git log`, `scripts/ci_check.py`, `wc -l`,
`grep` over `LEARNING_VERIFICATION.md`), not from an earlier summary taken on faith.

This is an honest account, not a victory lap. It says plainly what's solid, what's
intentionally scoped out, what's weaker than the README narrative might suggest, and
what a reasonable next phase looks like.

## What was built

- **36 projects**, organized into 4 phases: classical ML + cloud storage foundations
  (1–5), a full RAG stack hardened piece by piece (6–19), a tool-using/LangGraph agent
  stack (20–34), and a combined capstone — a "Clinical Research Assistant" — with an
  MLOps, cloud-integration, cost, and security pass (35–36), closed out with portfolio
  polish (37–40 equivalent: interview prep, docs, test sweep, this retrospective).
- **1,527 passing tests** across those 35 testable projects (the 36th, the capstone
  design doc, is intentionally a document with no code), confirmed fresh in this very
  session from a brand-new clone: `python3 scripts/ci_check.py` → 35 projects, 1,527
  tests, all green, lint clean (`ruff`), secret scan clean. That count has been
  byte-for-byte stable since Milestone 53 (2026-12-29) across many different sessions
  and containers — real evidence of no silent regression, not an assumption.
- **~29,700 lines of project source code** and **~19,900 lines of test code** (roughly
  2 lines of test for every 3 lines of implementation — a real, not token, test
  investment), plus **~29,000 lines of Markdown** documentation across READMEs,
  `PROGRESS.md`, `ROADMAP.md`, `REFERENCES.md`, and `INTERVIEW_PREP.md`.
- **84 commits across 29 distinct calendar days**, each one tied to a specific,
  numbered milestone and a real test run recorded in `PROGRESS.md` — the repo's own
  git history is the program's audit trail, which is exactly what it was designed to be.
- A working **local CI harness** (`scripts/ci_check.py` / `scripts/check.sh`) that lints,
  tests, and secret-scans every project in one command — used before every session's
  documentation was written, not just at the end.
- A capstone (`36-capstone-service`) that is a genuine integration, not a demo glued
  together for the README: it routes real requests through a reused RAG pipeline, a
  reused agent/planning layer, and a real trained classifier from Project 01, backed by
  real (LocalStack/GCP-emulator) cloud storage and event pipelines, with its own
  security review and load-tested performance numbers.

## What's genuinely strong

- **The test discipline held for the whole program.** Every milestone's `PROGRESS.md`
  entry cites real `pytest` output, and `ci_check.py`'s repo-wide number was re-verified
  independently (by summing raw `N passed` lines with `grep`/`awk`, not trusting the
  script's own summary) at several points, including this final session. Nothing in
  this portfolio rests on an invented test count.
- **The capstone is a real integration, not a showcase.** `35-capstone-design-doc`
  forced an explicit in-process-vs-HTTP tool-composition decision *before* any capstone
  code existed, and `36-capstone-service` was built incrementally against that decision
  across ten milestones (47–56) rather than written in one pass — each layer (routing,
  RAG, agent, MLOps, deployment, cloud, cost, security) has its own tests, not just the
  whole service's.
- **The security review (Milestone 56) names its own gaps instead of hiding them**: no
  authentication anywhere in the project, and the Dockerfile runs as root. Both are
  documented as concrete, scoped follow-ups rather than quietly left out of the
  checklist or glossed over with "production-ready" language.
- **The cloud story is honest about being emulated.** Every AWS/GCP milestone uses
  LocalStack-style or hand-built emulators, explicitly labeled as such in each project's
  README, with no real account ever created and no money ever spent — consistent with
  the program's standing rule, not a compromise discovered partway through.
- **The documentation is structurally enforced, not hand-maintained prose that can
  drift.** `INTERVIEW_PREP.md` is *generated* by `scripts/build_interview_prep.py` from
  the project READMEs' own heading structure (44 sections, ~190 Q&A pairs, parsed not
  copied by hand), so it can be regenerated any time a project's content changes instead
  of silently going stale.
- **Recovery discipline across sessions worked.** Several `PROGRESS.md` entries
  (e.g. the Milestone 59 entry) record a session starting from a broken or unexpected
  working-directory state and recovering it in place (fetch/checkout/reset/pull) rather
  than fabricating progress or silently skipping the recovery step the program's own
  rules require.

## What's intentionally scoped out

These are choices, documented as they were made, not gaps discovered now:

- **No real billed cloud usage anywhere.** Every AWS/GCP milestone is LocalStack,
  a hand-built emulator, or a free-tier-only call path. A real deployment (even a
  minimal one) to AWS or GCP, with a real bill, was never in scope and isn't done.
- **No authentication on any served API**, including the capstone. Every Flask service
  in this repo is reachable without credentials. This is fine for a local learning
  portfolio; it is the single largest gap between "portfolio project" and "something
  you'd actually expose to the internet."
- **No production deployment.** Docker Compose packaging exists (Milestone 53) and runs
  locally; nothing here runs on a real server, behind a real load balancer, or with a
  real domain.
- **No real LLM API calls.** By design, every "LLM" in this repo is either a from-scratch
  local model (the n-gram language model in Project 08) or an extractive/rule-based
  stand-in behind a swappable `LLMClient` interface. This was the right call for a
  program that must run with no paid API keys and no network dependency on a third
  party, but it means the portfolio has not exercised real LLM behavior (nondeterminism,
  real token costs, real prompt-injection against a real model, rate limits from a real
  provider) — only a faithful-looking simulation of it.
- **Secrets handling is minimal, not layered.** The secret scanner (`scripts/secret_scan.py`)
  checks for credential-shaped strings in the repo; there's no secrets manager, no
  rotation story, and no test of what happens if a real secret *did* leak.

## Where the program fell short of its own stated goals

- **The human-verification loop mostly did not close.** `LEARNING_VERIFICATION.md`
  currently has **44 rows, all marked "Not yet"** and **0 marked "Verified"** — checked
  directly in this session, not assumed. Every milestone that built a hands-on
  assignment for the user did post one (in `PROGRESS.md` and in the project's own
  README), but the loop back — the user actually doing the assignment and reporting
  findings — has not happened for a single one of them. This is the most honest gap to
  name: the program has been very good at producing verified *code* and close to
  nothing at producing verified *learning*, which was the other half of its purpose.
- **"Interview prep" sections are Claude-authored, not battle-tested.** They're grounded
  in what was actually built (Milestone 58 confirmed this by parsing the real README
  headings rather than inventing a list), but they have not been tried against a real
  interviewer or a real mock interview. They're a reasonable study aid, not a
  guarantee of interview performance.
- **Breadth was prioritized over depth in a few places.** Several Phase 2/3 milestones
  (e.g. the vector-DB comparisons, the agent-memory and agent-observability projects)
  are real and tested, but each is scoped to roughly one milestone's worth of effort —
  closer to "a solid first pass that demonstrates the concept end-to-end" than "the
  deepest possible treatment of that topic." For an interview, that's enough to speak
  to; for production use, several of these would need another full pass.
- **The acceleration to two sessions/day (from 2026-12-04 onward) compressed the
  calendar without compressing scope**, per `PROGRESS.md`'s own running log — but it
  also means less elapsed time between sessions for the user to actually engage with
  each milestone's hands-on assignment before the next one landed. The unclosed
  `LEARNING_VERIFICATION.md` loop above is very plausibly connected to that pace.

## Recommended next steps beyond the 60 milestones

In rough priority order for someone using this as an actual interview-prep portfolio:

1. **Close the verification loop first.** Before adding anything new, work through a
   handful of the 44 "Not yet" rows in `LEARNING_VERIFICATION.md` — pick ones from
   projects you're least confident explaining live, not just the easiest ones. This is
   higher-value than any new milestone: a reviewer or interviewer will test
   understanding, not test count.
2. **Add real authentication to the capstone** (`36-capstone-service`) — an API key or
   JWT check in front of `/chat`, with a real test for the unauthenticated-401 case.
   This is the single change that would most change the security review's "not
   hardened" column, and it's genuinely free (no paid service required).
3. **Try one real, free-tier cloud deployment**, end to end, for at least one project —
   e.g. deploy the RAG API (Project 14) to a genuine AWS/GCP free-tier service with no
   billing enabled, or Fly.io/Render's free tier, and write down what broke that the
   emulator didn't predict. The honest answer to "have you deployed anything real?"
   is currently "emulated only," which is a defensible but noticeably weaker answer
   than having done it once for real.
4. **Swap in one real LLM API call, behind the existing `LLMClient` interface**, for at
   least one project, using a genuinely free tier (a provider with a no-credit-card free
   tier, used sparingly). The interface was built from the start to make this a drop-in
   change (Project 08's README documents the trade-off explicitly) — doing it once
   would convert "the interface is designed for this" into "this has actually been
   exercised against a real model."
5. **Pick 2–3 projects for a genuine depth pass** rather than spreading further effort
   thin across all 36 — good candidates are the ones most likely to come up in an
   actual interview for the roles being targeted (the RAG capstone and the LangGraph
   agent capstone are the strongest candidates, since they're the most commonly asked
   about in AI engineering interviews).
6. **Run a deliberate-break exercise** across a few projects (the Milestone 59 hands-on
   assignment already suggests this for one project) — intentionally break an
   assertion, confirm the test suite actually catches it, then revert. Doing this
   across several projects (not just one) would be the cheapest way to raise
   confidence that "1,527 passing" reflects real coverage and not superficial tests.
7. **If the portfolio will be shown to others**, have someone other than Claude review
   at least the capstone's security-review section and the "what's scoped out" list in
   this file — an outside read is the best check that "honest about limitations" reads
   as honest rather than as boilerplate.

## Closing note

The program set out to build 60 milestones' worth of real, tested AI/ML engineering
work on an accelerated schedule without cutting scope or depth, and the code-and-tests
half of that held up under its own stated bar for all 60 milestones: every milestone
produced real output, real tests, and a real commit, and the final fresh-clone sweep
(Milestone 59, re-confirmed in this session) found nothing silently broken anywhere in
35 test suites. The weaker half is the human-learning loop this file names above — and
naming it plainly, with the real number (0 of 44 verified) rather than a softened one,
is itself the last piece of this milestone's job.
