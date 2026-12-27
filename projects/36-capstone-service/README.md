# Milestone 47 — Capstone Service Skeleton (`projects/36-capstone-service/`)

## What this is, in plain language

This is the first real build session of the Phase 4 capstone described in
[`projects/35-capstone-design-doc/README.md`](../35-capstone-design-doc/README.md)
(Milestone 46) — the "Clinical Research Assistant": one conversational
agent that will eventually route between a RAG tool (grounded answers over
a research-document corpus), a new tool wrapping Project 01's trained
breast-cancer classifier, and a calculator, with every turn security-gated
and audited.

This milestone does **not** wire in any of those real tools yet — that is
Milestones 48 (RAG), 49 (the agent/planning layer) and 50 (the new
diagnosis tool), exactly as the design doc's Milestone 47-56 build plan
lays out. Instead, this session builds the **skeleton**: the top-level
graph's control flow, with a no-op `act` node standing in for "call a real
tool," plus a brand-new 3-way router that decides which of those future
tools a message *would* need. The idea — the same "prove the frame before
the content" order Milestone 33 used for the original LangGraph shim — is
to get the control-flow seams (security gate, routing, auditing) fully
tested *before* adding the real tool calls that depend on them, so a
routing bug or a security-gate regression can never hide behind "well, the
RAG answer looked fine."

## Architecture

```mermaid
flowchart TB
    START(["START"]) --> GATE["security_gate\n(Milestone 43 scanner, reused unchanged)"]
    GATE -->|blocked| BLOCKED["blocked_render\n(fixed refusal reply)"]
    GATE -->|clean| ROUTE["route\n(NEW -- routing.classify_route)"]
    BLOCKED --> END1(["END"])
    ROUTE --> ACT["act\n(NO-OP STUB this milestone --\nreal tool calls start at Milestone 48+)"]
    ACT --> AUDIT["audit_output\n(Milestone 43 output scanner, reused unchanged)"]
    AUDIT --> END2(["END"])

    subgraph Routes["routing.classify_route(message) decides one of:"]
        R1["calculate\n(arithmetic -- Milestone 48+ wires\nin the existing calculator)"]
        R2["diagnosis_request\n(NEW decision boundary --\nMilestone 50 wires in the real tool)"]
        R3["research_question\n(Milestone 48 wires in the real RAG tool)"]
        R4["chitchat\n(fallback -- no tool)"]
    end
    ROUTE -.-> Routes
```

## Implementation guide

### How to run it

```bash
cd projects/36-capstone-service
python3 -m pytest tests/ -v
```

There is no server or demo script yet — this milestone is pure control
flow, exercised entirely through `tests/`. A `scripts/demo_skeleton.py`
that prints routing decisions for a handful of example messages is
included for manual exploration:

```bash
python3 scripts/demo_skeleton.py
```

### Key design decisions and trade-offs

- **`act` is a deliberate no-op, not a mock.** Its stub replies are
  prefixed `"[stub]"` so no test or demo output can be mistaken for a real
  tool result. This mirrors Milestone 3's precedent of transparently
  labeling a substitution rather than quietly faking a real result.
- **The new `route` node is the one genuinely new piece this milestone
  adds**, per the design doc's own "New components this introduces"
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

**Q: What would you build next, and why in that order?**
A: Milestone 48 wires the real RAG pipeline in behind the
`research_question` branch, reusing Milestone 45's
`RegistryDrivenRagTool` byte-for-byte — that's the lowest-risk real tool
to add first, since it's a straight reuse. Milestone 49 brings in the
planning/memory layer so multi-step requests get decomposed per sub-task.
Milestone 50 is deliberately last among the tool-wiring sessions because
it's the only genuinely new tool (the diagnosis classifier) and has the
hardest input-shape problem — fitting 30 structured numeric features into
a chat turn — so I wanted the easier, already-proven integrations done
first.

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

Report back in chat what you found for #1 and #2 — that's what gets
logged in `LEARNING_VERIFICATION.md` as actually verified by you.
