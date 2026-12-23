# Milestone 39 — MLOps: model/prompt version registry for the agents

## What this is, in plain language

Every agent built across Milestones 31-38 picks its "model" settings once,
at construction time, and never again: Milestone 8's answer generator has
always used `max_sentences=3, min_similarity=0.08`, and Milestone 36's
decomposer has always recognized the same fixed list of "and"-opener words.
If you ever want to try a *better* version of either one — more generous
answer length, a smarter opener word list — today that means editing the
source file directly, with no record of what the old behavior was, no way
to try the new version safely, and no way to flip back if it turns out
worse.

That's the real, practical problem a **model/version registry** solves in a
production ML system (this is what MLflow's Model Registry, SageMaker Model
Registry, or a team's own internal "model catalog" table all exist for):
register every version of a model/prompt you've ever built, under a stable
name; have one well-defined "this is what's currently live" pointer that a
caller can ask for without knowing version numbers; and make promoting a
new version — or rolling back — an explicit, auditable action instead of an
in-place file edit.

This project builds exactly that, scoped honestly for a toolchain with no
hosted/installable LLM: a registry for the two real things in this repo
that are versionable "models/prompts" in the classical sense —

1. **Milestone 8's `ExtractiveAnswerGenerator`** (the RAG answer backend) —
   a real "model" in the sense that matters here: a function with tunable
   hyperparameters that changes what answer comes out.
2. **Milestone 36's decomposer "and"-opener word list** — the closest thing
   this rule-based agent chain has to an LLM system prompt: a closed
   vocabulary that decides what the weakest splitting strategy recognizes.

Both get a real `v1` (exactly what's shipped since Milestones 8/36) and a
real, behavior-changing `v2`, registered side by side, with one promoted
("active") and resolved by default, and both still reachable by exact
version id or by `"latest"`.

## Architecture

```mermaid
flowchart TD
    subgraph Registry["ModelVersionRegistry (src/registry.py)"]
        AG_V1["answer_generator v1<br/>{max_sentences: 3, min_similarity: 0.08}<br/>(ACTIVE)"]
        AG_V2["answer_generator v2<br/>{max_sentences: 5, min_similarity: 0.05}"]
        DO_V1["decomposer_openers_prompt v1<br/>shipped Milestone 36 word list<br/>(ACTIVE)"]
        DO_V2["decomposer_openers_prompt v2<br/>v1 + summarize/explain/list/describe/compare"]
    end

    CALLER["Caller: resolve(component, version)"] -->|version=None| ACTIVE["active version"]
    CALLER -->|version='latest'| LATEST["most recently registered"]
    CALLER -->|version='v1' / 'v2'| EXACT["exact version"]

    ACTIVE --> Registry
    LATEST --> Registry
    EXACT --> Registry

    AG_V1 -->|build_answer_generator| GEN1["ExtractiveAnswerGenerator<br/>(Milestone 8, unmodified)"]
    AG_V2 -->|build_answer_generator| GEN2["ExtractiveAnswerGenerator<br/>(Milestone 8, unmodified)"]
    DO_V1 -->|build_decomposer| DEC1["decompose() using<br/>Milestone 36 strategies 1-5 unchanged<br/>+ v1 opener regex"]
    DO_V2 -->|build_decomposer| DEC2["decompose() using<br/>Milestone 36 strategies 1-5 unchanged<br/>+ v2 opener regex"]

    GEN1 --> OUT1["Different real answers<br/>on the same question"]
    GEN2 --> OUT1
    DEC1 --> OUT2["Different real splits<br/>on the same message"]
    DEC2 --> OUT2
```

## Implementation guide

### How to run it

```bash
cd projects/28-model-prompt-registry
python3 scripts/run_registry_demo.py        # writes reports/registry_demo_report.json
python3 -m pytest tests/ -v                 # 39 tests
```

### Key design decisions and trade-offs

- **Three distinct resolution modes, not one "give me a version" call.**
  `resolve(component, version=None)` means "active" (what production should
  use); `resolve(component, "latest")` means "most recently registered,
  regardless of active"; `resolve(component, "v1")` means "this exact one."
  Collapsing `"latest"` into "active" is the single most common real-world
  model-registry bug — it means registering a new model silently puts it
  into production. Keeping them separate, and testing that they
  **deliberately diverge** the moment an unpromoted version is registered
  (`tests/test_registry.py::TestLatestVersusActiveDivergence`), is the one
  design choice this whole project is really about.
- **The registry stores inert config, not live objects.** `register()`
  takes a config dict or tuple, not a constructed `ExtractiveAnswerGenerator`
  instance. A registry of live, shared, mutable objects risks two different
  "versions" silently aliasing the same mutable state; building a fresh
  object from config on every `resolve()`/`build_*()` call avoids that
  entirely, at the (acceptable, cheap) cost of reconstructing on each call.
- **The decomposer's strategies 1-5 are reused completely unchanged, as
  live code, not copy-pasted.** `versioned_components.build_decomposer()`
  calls Milestone 36's own private `_split_numbered_list`/`_split_on` and
  its four compiled regexes directly off the live `task_decomposer` module
  object (via `importlib`, not a static `from ... import`) — only strategy
  6's regex is rebuilt from the resolved opener word list. This means a new
  opener version can only ever change strategy 6's behavior, exactly
  matching Milestone 36's own "pick the first strategy that fires" design,
  and guarantees zero drift from Milestone 36's actual shipped strategies
  1-5 if that module is ever revised.
- **`v1` of each component is the real, live shipped default — not a stand-in.**
  `answer_generator` v1 is read as a literal `{"max_sentences": 3,
  "min_similarity": 0.08}` (Milestone 8's actual constructor defaults), and
  `decomposer_openers_prompt` v1 is imported live from Milestone 36's module
  (`SHIPPED_REQUEST_OPENERS`), not copy-pasted — so this registry can never
  silently claim a "v1" that doesn't match what's actually running.
- **Registering a duplicate version id is a hard error, not a silent
  overwrite** (`DuplicateVersionError`). A registry where "exact version"
  lookup could return a different artifact next week than it did today
  would break the one guarantee exact-version resolution is supposed to
  make.
- **A new version never auto-promotes itself to active** unless
  `activate=True` is passed, with one honest exception: the very *first*
  version ever registered for a component always becomes active
  automatically, since a component with exactly one version but no active
  pointer would be a pure footgun with no legitimate use.

### Real test results

```
$ python3 -m pytest tests/ -v   (from projects/28-model-prompt-registry/)
...
39 passed in 0.08s
```

Repo-wide, `python3 scripts/ci_check.py` (28 projects, 1037+ tests total,
plus the repo-wide secret scan): **all green** — every prior milestone's
tests still pass unchanged, and this milestone's code only ever *reads*
Milestone 8's and Milestone 36's modules, never edits them.

### A real, honest finding from building this

The decomposer's own module docstring (Milestone 36) names "What is RAG and
summarize chunking" as a specific, acknowledged example its shipped opener
list fails to split, because `"summarize"` isn't in
`task_decomposer._REQUEST_OPENERS`. `tests/test_versioned_components.py::
TestBuildDecomposerFromResolvedVersion::test_v1_decomposer_still_has_
milestone_36s_documented_recall_gap` pins that this registry's own `v1`
still reproduces that exact documented limitation (honesty: v1 is not
secretly better than what Milestone 36 shipped), while
`test_v2_decomposer_closes_the_documented_recall_gap` proves `v2` — a real,
five-word addition (`summarize`, `explain`, `list`, `describe`, `compare`)
— genuinely fixes that exact named gap, not a different, easier case.

## Interview prep

**Q1: Walk me through why you separated "active" from "latest" in your
registry's resolution logic instead of just returning the newest version.**
A: Because those answer two different real questions. "Active" is "what
should a production caller use right now" — a pinned pointer that only
moves when someone explicitly promotes a version. "Latest" is "what was
most recently registered" — useful for testing a brand-new version before
you trust it in production. If I collapsed them, registering a new model
would silently put it live the moment it's registered, which is exactly
the kind of surprise a real model registry (MLflow, SageMaker) is built to
prevent with staging/production stage separation. I wrote a test suite
specifically around the moment those two diverge, because that's the
behavior that actually matters, not just "can I look up a version by id."

**Q2: Your registry stores config dicts instead of constructed objects.
Why, and what would go wrong if you stored live instances instead?**
A: If two different "versions" ever shared or mutated the same live object
— or if a caller mutated an object they got back from `resolve()` — that
corruption would leak into every future resolution of that version, and
you'd have no way to tell your registry had drifted from what was actually
registered. Storing inert, immutable config and building a fresh object on
every call means each resolution is independent and reproducible, at the
cost of rebuilding the object each time, which for something this
lightweight is a trade I'm happy to make.

**Q3: How did you make sure your "v2" opener list change actually fixes
something real, instead of just looking like an improvement?**
A: Milestone 36's own code comments already documented a specific failure
case — a sentence with "and summarize" that the shipped opener list
doesn't catch. I wrote one test that pins the *existing* v1 behavior still
failing on that exact sentence (so I'm not claiming v1 is secretly better
than what's shipped), and a second test proving v2 splits that exact
sentence correctly. That's a stronger claim than "I added some words that
seem useful" — it's a verified fix to a named, pre-existing gap.

**Q4: Your `build_decomposer()` reaches into another module's private
(underscore-prefixed) functions. Isn't that a code smell?**
A: Normally, yes — but here it's a deliberate, documented choice for a
specific reason: Milestone 36's decomposer has five strategies that never
change and one (the "and"-opener list) that's exactly what I need to
version. Re-implementing all six strategies in this project would risk
silent drift from Milestone 36's actual behavior the moment that module
changes. Instead I import the live module object and call its private
helper functions directly, so strategies 1-5 are guaranteed to always be
exactly what Milestone 36 ships — I only replace the one piece I actually
need to parameterize. I documented this trade-off explicitly in the module
docstring rather than hiding it.

**Q5: What's missing from this registry that a real production model
registry would need?**
A: Persistence (this is in-memory, and resets whenever the process
restarts — a real registry would back this with a database or S3/GCS, the
same pattern I used for Milestone 5's experiment tracker and Milestones
10/11's local storage emulators), multi-process/concurrent-writer safety,
access control over who can promote a version to active, and real
evaluation metrics gating a promotion (right now a human — or a future
milestone's own evaluation harness, like Milestone 20's RAG eval suite —
decides when to call `set_active`; this registry only makes that decision
safe and auditable once it's made, not automatic).

**Q6: Why didn't you version anything from the vector database or RAG API
projects — aren't those "models" too?**
A: They don't have a swappable hyperparameter or prompt surface the way the
answer generator and decomposer do — Milestone 17's vector index is
deterministic given its input chunks, and the RAG API (Milestone 25) is a
thin HTTP wrapper with no tunable generation config of its own; it already
calls into the answer generator this registry versions. I scoped this
milestone to the two places in the repo where "which version of this
config should I be using" is a real, live question, rather than registering
something just to pad out the component count.

## Hands-on assignment for you (beginner-friendly, ~15-20 min)

1. Run `python3 scripts/run_registry_demo.py` and open
   `reports/registry_demo_report.json`. Look at `resolution_modes_demo` —
   why does `resolve_latest_version` already say `"v2"` while
   `active_version_id` still says `"v1"`?
2. Open `tests/test_registry.py` and read
   `TestLatestVersusActiveDivergence::test_latest_diverges_from_active_after_an_unpromoted_registration`.
   In your own words, why would a registry that didn't distinguish these two
   be dangerous in a real production system?
3. In `src/versioned_components.py`, read `build_decomposer()`'s docstring.
   Why does changing the `decomposer_openers_prompt` version only ever
   affect strategy 6, and never strategies 1-5?

Report back in chat what you found — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
