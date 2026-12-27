# Milestones 47-48 — Capstone Service: Skeleton + Real RAG Wiring (`projects/36-capstone-service/`)

## What this is, in plain language

This is the Phase 4 capstone described in
[`projects/35-capstone-design-doc/README.md`](../35-capstone-design-doc/README.md)
(Milestone 46) — the "Clinical Research Assistant": one conversational
agent that routes between a RAG tool (grounded answers over a
research-document corpus), a new tool wrapping Project 01's trained
breast-cancer classifier, and a calculator, with every turn security-gated
and audited.

Milestone 47 built the **skeleton**: the top-level graph's control flow,
with a no-op `act` node standing in for "call a real tool," plus a
brand-new 3-way router that decides which of three future tools a message
*would* need. The idea — the same "prove the frame before the content"
order Milestone 33 used for the original LangGraph shim — was to get the
control-flow seams (security gate, routing, auditing) fully tested
*before* adding the real tool calls that depend on them.

**Milestone 48 wires in the first real tool**: the `research_question`
branch now calls a real, live `RegistryDrivenRagTool` (reused
byte-for-byte from Milestone 45) instead of returning a `"[stub]"` reply.
A question routed to `research_question` gets a real, grounded, cited
answer from the Milestone 16 research corpus, scanned twice for indirect
prompt injection (once inside the tool itself, once again by this
project's own `audit_output` node, now fed the tool's real sources). The
`calculate` and `diagnosis_request` branches are still deliberate stubs —
Milestones 49 and 50 wire those in next.

## Architecture

```mermaid
flowchart TB
    START(["START"]) --> GATE["security_gate\n(Milestone 43 scanner, reused unchanged)"]
    GATE -->|blocked| BLOCKED["blocked_render\n(fixed refusal reply)"]
    GATE -->|clean| ROUTE["route\n(routing.classify_route)"]
    BLOCKED --> END1(["END"])
    ROUTE --> ACT["act\n(per-route dispatch)"]
    ACT --> AUDIT["audit_output\n(Milestone 43 output scanner --\nnow fed real RAG sources)"]
    AUDIT --> END2(["END"])

    subgraph Routes["routing.classify_route(message) decides one of:"]
        R1["calculate\n([stub] -- Milestone 49+ wires\nin the existing calculator)"]
        R2["diagnosis_request\n([stub] -- Milestone 50 wires\nin the real classifier tool)"]
        R3["research_question\nREAL as of Milestone 48:\nRegistryDrivenRagTool\n(Milestone 45, reused unchanged)\n-> real RagPipeline\n-> Milestone 16 corpus"]
        R4["chitchat\n(fixed reply -- no tool)"]
    end
    ROUTE -.-> Routes
    R3 -.->|cited answer +\nsources| ACT
```

## Implementation guide

### How to run it

```bash
cd projects/36-capstone-service
python3 -m pytest tests/ -v
```

`scripts/demo_skeleton.py` prints routing decisions (and, for
`research_question`, a real cited answer) for a handful of example
messages, for manual exploration:

```bash
python3 scripts/demo_skeleton.py
```

### Key design decisions and trade-offs

- **`act` is a deliberate no-op for routes with no real tool yet, not a
  mock.** Its `calculate`/`diagnosis_request` stub replies are prefixed
  `"[stub]"` so no test or demo output can be mistaken for a real tool
  result. This mirrors Milestone 3's precedent of transparently labeling
  a substitution rather than quietly faking a real result.
- **Milestone 48 reuses Milestone 45's `RegistryDrivenRagTool`
  byte-for-byte**, loaded directly from
  `projects/34-phase3-langgraph-capstone/src/registry_rag_tool.py` rather
  than reimplemented — exactly what the Milestone 46 design doc's build
  plan calls for. That one class already builds a real `RagPipeline` from
  a registry-resolved `answer_generator` version and scans/sanitizes every
  answer for indirect prompt injection before it leaves the tool, so this
  project gets all of that for free and never has to keep a second copy
  of that wiring in sync.
- **A module-name collision between this project and Milestone 34 had to
  be worked around deliberately.** Both projects have their own
  `capstone_access.py` and `capstone_graph.py`. Reusing Milestone 34's
  `src/` directory on `sys.path` the way every other dependency is pulled
  in would silently shadow *this* project's own same-named modules (a
  real bug caught while wiring this milestone in: `conftest.py` started
  importing Milestone 34's `capstone_graph.py` instead of this project's
  own). The fix: `capstone_access.py` loads Milestone 34's
  `registry_rag_tool.py` by explicit file path via `importlib.util`
  instead of adding its directory to `sys.path` at all — it still gets to
  do `from capstone_access import (...)` and resolve to *this* module
  (via Python's own `sys.modules` cache for a module still mid-import),
  without ever touching the global import path.
- **The `act` node's real-tool call never crashes the turn.** If the RAG
  tool reports a real failure (`ToolResult.ok is False`), `act_node`
  returns a safe, clearly-worded fallback reply instead of propagating the
  exception — tested directly in
  `tests/test_research_question_rag_wiring.py::test_rag_tool_failure_falls_back_to_a_safe_reply_instead_of_crashing`
  against a fake failing tool, not just the tool's own already-tested
  happy path.
- **`CapstoneGraphDeps.rag_tool` is a per-session dependency, built once.**
  Same "expensive cold start (chunk/embed/index the whole corpus) paid
  once, cheap-to-rebuild graph" split every RAG tool in this repo follows
  — proven directly by
  `test_rag_tool_is_built_once_and_reused_across_turns`, and still
  overridable by a caller who wants to pin a specific
  `answer_generator` version (`test_rag_tool_can_be_pinned_to_a_specific_answer_generator_version`).
- **The new `route` node is the one genuinely new piece Milestone 47
  added**, per the design doc's own "New components this introduces"
  table: no prior milestone ever routed across a *structured-numeric*
  tool input (the future diagnosis tool) and two free-text tools
  (calculator, RAG) at once — Milestone 32's own router only ever chose
  between the latter two.
- **Routing priority**, implemented in `src/routing.py`:
  1. A valid arithmetic expression (reusing Milestone 32's
     `_find_arithmetic_expression` unchanged) always wins, even over a
     clinical-domain noun in the same message — the same "arithmetic is
     unambiguous, trust it outright" precedent Milestone 32 already set,
     now proven to extend to a third tool.
  2. A **non-question** message with a diagnosis action verb
     (`classify`/`diagnose`/`predict`) *and* either a clinical-sample
     noun (`patient`/`tumor`/`sample`) or a structured `key=value`
     feature payload (e.g. `radius_mean=14.2`) routes to
     `diagnosis_request`.
  3. Anything else that looks like a genuine question (reusing
     Milestone 31's `_looks_like_a_question` unchanged) routes to
     `research_question`.
  4. Everything else falls back to `chitchat`.
- **The question-first check is the real new decision boundary**, and
  it's deliberately there to catch the exact "routing ambiguity" risk the
  design doc flagged in advance: a message that *mentions* the clinical
  domain but is actually an information-seeking question (e.g. "What does
  a high mean radius mean for a tumor?", or even "How do doctors diagnose
  breast cancer in general?" — which contains a diagnosis verb but is
  still a question) must land on `research_question`, never
  `diagnosis_request`. Both cases are pinned as dedicated regression
  tests in `tests/test_routing.py`, not left as something a future
  session might accidentally break.
- **No real corpus-keyword matching yet, by design.** Milestone 32's
  `_mentions_known_topic` (matching against the real indexed corpus's
  derived keywords) is deliberately *not* reused here for the
  `research_question` branch — that would couple this skeleton to the
  real RAG pipeline's corpus before Milestone 48 actually wires it in.
  This session's `research_question` branch is a general "is this a
  question" check; Milestone 48's session can tighten it with real
  corpus-keyword matching once the real tool exists to route to.
- **`CapstoneGraphDeps.routed`** is a small, test-only convenience list
  (every route this graph instance has chosen, in order) that exists
  purely so this milestone's own integration tests can assert the
  skeleton's control flow end-to-end without reaching into the tracer's
  internals. It is expected to be dropped once Milestones 48-50 make
  real per-route tool calls (and their own tracer events) a more useful
  signal.

### What's reused, unchanged, from earlier milestones

| Reused from | Module | What it does here |
|---|---|---|
| Milestone 43 | `injection_detector.scan_text` / `redact_matches` | `security_gate` node |
| Milestone 43 | `output_scanner.scan_rag_answer` | `audit_output` node |
| Milestone 33 | `langgraph_shim` (`StateGraph`/`START`/`END`) | the graph itself |
| Milestone 27 | `tracer.Tracer` | per-node structured tracing |
| Milestone 32 | `multi_tool_planner._find_arithmetic_expression` | the `calculate` route check |
| Milestone 31 | `function_calling._looks_like_a_question` | the `research_question` route check |
| Milestone 45 | `registry_rag_tool.RegistryDrivenRagTool` (byte-for-byte) | `act` node's `research_question` branch — real RAG tool |
| Milestone 39 | `component_versions.build_default_registry` / `versioned_components.ANSWER_GENERATOR_COMPONENT` | resolves which `answer_generator` version the RAG tool is built from |
| Milestone 9 | `pipeline.RagPipeline` (via `RegistryDrivenRagTool`) | the real retrieval pipeline over the Milestone 16 corpus |

## Interview prep

**Q: Why build a no-op skeleton session before wiring in any real tool?**
A: Because this capstone's top-level graph has three control-flow seams
(a security gate, a 3-way router, an output audit) that are each
independently testable without any real tool behind them. If I'd wired in
the RAG tool first, a routing bug could hide behind "well, the RAG answer
came back and looked plausible" — I wouldn't actually know whether the
router sent the message to the right place or got lucky. Proving the
control flow first, with a clearly-labeled stub `act` node, means every
later milestone's integration test only has to prove "the right *real*
tool ran," not "the right tool ran *and* the routing logic underneath it
is sound" at the same time.

**Q: Walk me through your router's decision boundary and the hardest
edge case you had to handle.**
A: It's priority-ordered: arithmetic first, since a parseable expression
is an almost zero-false-positive signal; then a diagnosis request, but
only if the message is *not* phrased as a question and has both an action
verb and either a clinical noun or a structured numeric payload; then any
remaining question goes to the research route; everything else is
chitchat. The hardest case was a message that's *about* the clinical
domain but isn't actually asking for a classification — "What does a high
mean radius mean for a tumor?" or "How do doctors diagnose breast cancer
in general?" Both mention the domain, and the second one even uses one of
my diagnosis action verbs, but both are genuine questions, so my
question-check runs before the action-verb check and keeps them on the
research-question route. I wrote both as dedicated regression tests
before building anything downstream of them.

**Q: Why didn't you reuse the existing corpus-keyword matcher for the
research-question route, the way Milestone 32's agent does?**
A: Because that matcher is derived from the real indexed document corpus,
and Milestone 48 — not this session — is the one that actually wires the
real RAG pipeline into this graph. Coupling this skeleton's router to that
corpus now would mean a routing decision that *looks* grounded in real
data but isn't actually backed by a real tool yet. I kept this session's
research-question check to a general "is this phrased as a question"
test, which is honest about what's actually been built so far, and left
tightening it with real corpus keywords to the session that has a real
corpus to check against.

**Q: How did you verify the skeleton's control flow without a real tool
to call?**
A: Two layers of tests. `test_routing.py` exercises `classify_route`
directly — no graph involved — against the three synthetic intents the
design doc calls for (arithmetic, a diagnosis request, a research
question) plus the chitchat fallback and the adversarial ambiguity cases.
`test_capstone_graph.py` then drives the whole compiled graph end-to-end
and asserts on the tracer's recorded node sequence — for example, a
malicious message's trace is exactly `["security_gate", "blocked_render"]`
and never touches `route` or `act` at all, which is a stronger guarantee
than just checking the final reply text.

**Q: Why reuse Milestone 45's `RegistryDrivenRagTool` instead of writing a
new RAG tool for this project?**
A: Because it already does exactly what this branch needs — a real
`RagPipeline` built from a registry-resolved `answer_generator` version,
with Milestone 43's indirect-injection scan applied before an answer ever
leaves the tool — and the design doc explicitly calls for reusing it
byte-for-byte. Writing a second copy would mean two places that could
drift out of sync every time the RAG pipeline or the injection scanner
changes. I loaded the actual class file with `importlib.util` rather than
copy-pasting its code, so this project always runs the real, current
version of that tool.

**Q: You mentioned a module-name collision — what happened and how did
you catch it?**
A: Milestone 34's project and this one both have a `capstone_access.py`
and a `capstone_graph.py` (reasonable, since both are top-level capstone
graphs). My first attempt added Milestone 34's `src/` directory straight
onto `sys.path`, the same way every other dependency project is pulled
in. That's fine for every other project because their module names are
unique — but for these two, Python's import system just finds whichever
same-named file comes first on the path. I caught it immediately because
`pytest` failed with an `ImportError` for a symbol (`ConversationalAgent`)
that only exists in Milestone 34's own `capstone_graph.py`, not mine —
the traceback pointed straight at `34-phase3-langgraph-capstone/src/
capstone_graph.py`, which told me the wrong file was being imported. The
fix was to stop putting that whole directory on the path and instead load
just the one file I needed (`registry_rag_tool.py`) by its exact path.

**Q: How do you keep a bad RAG retrieval from crashing a whole turn?**
A: `RegistryDrivenRagTool.call` already never lets an internal pipeline
exception escape — it catches it and returns a `ToolResult` with
`ok=False` and an error message instead. My `act_node` checks that flag:
on success it builds a cited reply from the real answer and sources; on
failure it returns a clearly-worded "couldn't find a grounded answer"
reply instead, and the turn still completes and still gets audited. I
tested that path directly with a fake tool that always reports failure,
rather than only testing the real tool's happy path.

**Q: What would you build next, and why in that order?**
A: Milestone 49 brings in the planning/memory layer so multi-step
requests get decomposed per sub-task, reusing the same real RAG tool this
milestone just wired in as one of the planner's tools. Milestone 50 is
deliberately last among the tool-wiring sessions because it's the only
genuinely new tool (the diagnosis classifier) and has the hardest
input-shape problem — fitting 30 structured numeric features into a chat
turn — so I wanted the easier, already-proven integrations (RAG, then the
planner reusing it) done first.

## Hands-on assignment for you (beginner-friendly, ~15-20 min)

1. Open `src/routing.py` and read the three "priority rule" comments in
   the module docstring. For the message `"This patient's radius_mean is
   14.2, so what is 14.2 + 1?"`, trace through the priority rules by hand
   and say which route it should take — then check your answer against
   `tests/test_routing.py::test_arithmetic_beats_a_clinical_noun_present_in_the_same_message`.
2. Run `python3 -m pytest tests/test_capstone_graph.py -v` and find the
   test that proves a malicious message's trace never reaches the `route`
   node. In one or two sentences, explain why checking the *trace event
   sequence* is a stronger test than just checking that the final reply
   text looks like a refusal.
3. Pick one of the two adversarial "routing ambiguity" test cases in
   `tests/test_routing.py` (the ones with `does_not_misroute_to_diagnosis`
   in their name) and write, in your own words, why that exact wording
   is a realistic thing a real user might type — not just a contrived
   edge case.
4. Run `python3 scripts/demo_skeleton.py` and compare the real answer it
   prints for `"What is a vector database?"` against the one for `"How do
   doctors diagnose breast cancer in general?"`. The second one's reply
   says the retrieved documents "don't appear to contain information
   relevant enough" — open `tests/test_research_question_rag_wiring.py`
   and find the fallback path this is (or isn't) an example of. Is this a
   bug, or working as designed? (Hint: compare it to
   `test_rag_tool_failure_falls_back_to_a_safe_reply_instead_of_crashing`
   — is a low-similarity retrieval the same kind of failure as a tool
   error, or a different, expected outcome of a real, honest pipeline?)
5. Open `tests/test_research_question_rag_wiring.py` and read
   `test_different_research_questions_produce_genuinely_different_answers`.
   In one sentence, explain why asserting the two answers are *different*
   is a better test than just asserting the pipeline "ran without
   crashing."

Report back in chat what you found for #1, #2, and #4 — that's what gets
logged in `LEARNING_VERIFICATION.md` as actually verified by you.
