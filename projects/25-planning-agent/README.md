# Milestone 36 — Planning agent: task decomposition, tested on real multi-step prompts

## What this is, in plain language

Every agent built so far (Milestones 31-35) answers **one request per
turn**: it reads the whole message, decides which single tool (if any)
fits, calls it, and replies. That's fine when a user asks one thing at a
time -- but real users don't always do that. Someone might type "Compute
12 times 4 and also tell me what overfitting is" as a single message, and
a good assistant should notice that's actually *two* separate asks and
answer both, not just grab the first one it recognizes (or get confused
and answer neither).

This milestone builds that missing layer: a **planning agent** that first
splits ("decomposes") an incoming message into an ordered list of
independent sub-tasks, then runs *each* sub-task through the existing,
battle-tested agent from Milestone 34 (the one with retries and graceful
fallback already built in), and finally stitches the individual answers
back into one combined reply. If a message turns out to only be one
request, nothing new happens -- it behaves exactly like Milestone 34 always
did. The new work only kicks in when there's genuinely more than one
request to handle.

There's no hosted LLM available in this environment (documented in every
prior milestone's README and re-verified here), so "where does one request
end and the next begin" is solved the same way "which tool fits this
message" was solved in Milestones 31-32: with small, deliberately narrow,
well-tested regex-based rules, with every known false-positive/false-negative
documented rather than hidden.

## Architecture

```mermaid
flowchart TD
    USER["User message<br/>e.g. 'Compute 12*4 and also what is overfitting?'"]

    subgraph M25["Milestone 36 (this project) — new orchestration layer"]
        direction TB
        DECOMP["task_decomposer.py<br/>decompose_into_subtasks()<br/>(numbered list / ';' / '?' sentences /<br/>'then' / 'also' / 'and' + opener word)"]
        AGENT["PlanningAgent.run()<br/>loops over sub-tasks, in order"]
        SYNTH["synthesize_final_reply()<br/>combine per-sub-task replies<br/>into one numbered answer"]
    end

    subgraph M34["Milestone 34 graph (reused unchanged, once per sub-task)"]
        direction TB
        plan[plan] -->|DirectReply| direct[direct_reply]
        plan -->|FunctionCall| exec[execute_tool]
        exec -->|retry / fallback / render| render[render / fallback]
    end

    subgraph Tools["Real tools (Milestones 20-21, unchanged)"]
        direction TB
        CALC[CalculatorTool]
        RAGTOOL["RagQueryTool<br/>(Flask test_client -> real RAG API)"]
    end

    USER --> DECOMP
    DECOMP -->|"['Compute 12*4', 'what is overfitting?']"| AGENT
    AGENT -->|one call per sub-task| M34
    exec --> CALC
    exec --> RAGTOOL
    M34 -->|per-sub-task final_reply| SYNTH
    SYNTH --> FINAL["Final combined reply<br/>'1. 12*4 = 48<br/>2. Overfitting is ...'"]
```

The only genuinely new runtime code is `task_decomposer.py` (the
splitting logic) and `planning_agent.py` (the orchestration/synthesis
loop) -- both sit **above** the existing, unchanged
plan → execute_tool → render graph from Milestone 34, which this project
calls once per decomposed sub-task via `planning_access.py`'s re-export
chain (`planning_access` → Milestone 35's `integration_access` →
Milestone 34's `recovery_access` → ... → Milestone 31's `function_calling`).

## Implementation guide

### Run it

```bash
cd projects/25-planning-agent
python3 -m pytest tests/ -v                 # 40 tests
python3 scripts/run_planning_demo.py        # writes reports/planning_demo_report.json
```

No API keys, no network calls outside this machine, no paid services --
`RagQueryTool` calls the real Flask app in-process via `test_client()`,
exactly as every prior agent milestone does.

### Real demo output

`scripts/run_planning_demo.py` runs 8 real prompts (2 single-step control
prompts + 6 genuinely multi-step ones, one per decomposition strategy)
through `PlanningAgent` and records the full, real output to
`reports/planning_demo_report.json`. Summary from the actual run:

| Prompt | Split? | Sub-tasks | Tool(s) routed to |
|---|---|---|---|
| "What is overfitting in machine learning?" | No | 1 | `query_knowledge_base` |
| "Compute 15 * 12" | No | 1 | `calculate` |
| "1. Compute 7*8 2. What is a text embedding? 3. Compute 100/5" | Yes (numbered list) | 3 | calc, RAG, calc |
| "What is RAG; what is chunking?" | Yes (semicolon) | 2 | RAG, RAG |
| "What is overfitting? What is data leakage?" | Yes (question sentences) | 2 | RAG, *none* (see below) |
| "Compute 9*9 and then tell me what an embedding is" | Yes ("and then") | 2 | calc, *none* (see below) |
| "What is train/test splitting and also compute 3+4" | Yes ("also") | 2 | RAG, calc |
| "Compute 6*7 and also what is your favorite color?" | Yes ("and" + opener) | 2 | calc, *none* (correctly out-of-domain) |

15 total sub-tasks executed across the 8 prompts, **all 15 came back
`ok: true`** -- including the two that correctly fell through to a plain
`DirectReply` rather than a tool (see the honesty note below; a
`DirectReply` is a correct, not a failed, outcome).

### Key design decisions and trade-offs

- **Try one decomposition strategy at a time, in priority order, not all
  of them chained.** `task_decomposer.py` tries the strongest, least
  ambiguous signal first (an explicit numbered list) down to the weakest,
  most heuristic one ("and" immediately followed by a question-opener
  word), and stops at the first strategy that produces 2+ real segments.
  Chaining every strategy indiscriminately would let a weak, low-confidence
  split re-split output an earlier, stronger strategy already trusted, with
  no way to tell afterward which boundary was reliable.
- **A decimal point must never be mistaken for a list marker.** The
  numbered-list regex requires the character right after a marker's
  trailing whitespace to be a *letter*, specifically so `"Compute 2.5 * 4"`
  is never misread as marker `"2."` followed by item text `"5 * 4"` (a
  decimal point is always followed by a digit, never a letter) --
  `tests/test_task_decomposer.py::test_decimal_arithmetic_is_not_mistaken_
  for_a_numbered_list` pins this directly.
- **A minimum real-segment length, so a split that drops real content is
  rejected outright rather than silently losing it.** `"ok; What is a
  vector database?"` *would* split into `["ok", "What is a vector
  database?"]` on the semicolon, but `"ok"` is too short to be a real
  sub-task -- so the whole message is returned unchanged instead of
  quietly discarding `"ok"`'s content. See
  `test_split_dropping_below_two_real_segments_falls_back_to_whole_message`.
- **Single-sub-task pass-through is exact, not a 1-item wrapper.** When a
  message doesn't actually decompose, `PlanningAgent.run().final_reply` is
  byte-identical to calling Milestone 34's `run_recovery_agent()` directly
  for that message -- not a `"1. ..."`-prefixed version of the same
  answer. This is what keeps `PlanningAgent` a strict superset of every
  prior milestone's single-turn behavior, verified directly in
  `TestSingleStepPassThrough`.
- **Reuse the full retry/fallback graph per sub-task, not a bare tool
  call.** A multi-step request gets the *same* resilience per step that a
  single-step request already has from Milestone 34 -- a sub-task whose
  tool times out still retries and falls back gracefully instead of
  crashing the whole plan.

## Honesty notes (same discipline as every prior milestone)

- **Two sub-tasks in the real demo run correctly fell through to
  `DirectReply` instead of a tool, and that's accurate, pre-existing
  router behavior, not a bug introduced by this milestone.** `"What is
  data leakage?"` and `"tell me what an embedding is"` are both
  conceptually in-domain, but: (1) `"data leakage"` doesn't contain any of
  the keywords `derive_topic_keywords()` actually derives from the
  corpus's document titles (`"leakage"`/`"leak"` isn't one of them), and
  (2) `"tell me what an embedding is"` doesn't satisfy the existing
  `_looks_like_a_question()` check from Milestone 31 (it has no `"?"` and
  doesn't start with a recognized WH-word or one of the exact phrases
  `("explain", "tell me about", "define", "describe")` -- `"tell me
  about"` is recognized, `"tell me"` alone isn't). Both are genuine,
  pre-existing limitations of the Milestone 31/32 router that this
  milestone's decomposer correctly exposes rather than papers over by
  special-casing its own sub-task text -- the router sees each sub-task
  exactly the way it would see that text as a standalone message, with no
  new leniency invented for it.
- **The weakest decomposition strategy ("and" + opener word) and the
  "then"/"also" strategies have real, documented false-positive/
  false-negative risk**, pinned directly by tests rather than claimed
  away: `"Please also check the weather"` (a single request) still splits
  because both halves clear the minimum length bar, while `"What is RAG
  and vector databases in general?"` (one grammatical question) correctly
  does *not* split because "databases" isn't a recognized request-opener
  word. Neither is "fixed" by hand-tuning against these specific examples,
  because that would just be overfitting the decomposer to this project's
  own test set rather than building something that generalizes -- the
  same discipline Milestone 35's README applies to the agent's own
  topic-keyword router.
- This project did **not** modify Milestone 34's graph, Milestone 31/32's
  planner or router, or either tool -- all reused unchanged via
  `planning_access.py`'s wiring, exactly like Milestones 22-35 reuse each
  other.

## Interview prep

**Q: Walk me through what "task decomposition" means for an agent, and
why none of your earlier agent milestones needed it.**
A: Every agent before this one assumed a message maps to at most one tool
call -- the planner picks a single action and replies. That's a real
simplifying assumption that holds for most single-question interactions,
but it breaks the moment someone asks for two things in one message, like
"compute this and also tell me that." Task decomposition is the layer that
notices a message actually contains multiple independent requests and
splits it into an ordered list of them *before* handing anything to the
existing single-request planner, so each piece gets routed and answered on
its own.

**Q: You don't have a hosted LLM available. How did you actually implement
the splitting logic, and what are its limits?**
A: It's a deterministic, rule-based splitter -- the same constraint and
the same general approach as the tool router in Milestones 31-32. I
ordered a small set of strategies from strongest signal to weakest: an
explicit numbered list first, down to the word "and" followed by a
question-opener word last. I only use the first strategy that produces a
real, multi-segment split, and I wrote tests that pin the exact known
false positives (like "Please also check the weather" splitting when it
shouldn't) and false negatives (like "and vector databases" not splitting
when it probably should) rather than claiming the heuristic is complete.
It's honest about being a heuristic, not a real parser.

**Q: How did you avoid making this a second, disconnected agent instead of
an actual extension of your existing one?**
A: `PlanningAgent` doesn't reimplement routing, tool-calling, retries, or
fallback at all -- it calls Milestone 34's existing compiled graph once per
decomposed sub-task, completely unchanged. The only genuinely new code is
the splitter and the loop/synthesis logic around it. That also means a
single-step message (the overwhelming majority of real traffic, probably)
gets byte-identical behavior to before -- I verify that directly with a
parity test that compares `PlanningAgent`'s reply to calling the old graph
directly for the same message.

**Q: Running your decomposer on real prompts surfaced two sub-tasks that
got `DirectReply` instead of a real tool answer. Why didn't you treat that
as a bug in your own code and fix it?**
A: Because it isn't my code's bug -- it's a pre-existing gap in the
Milestone 31/32 router (a keyword miss for "data leakage," and a phrase
match miss for "tell me X" vs. the recognized "tell me about X"), and my
decomposer is correctly handing that sub-task to the router exactly the
way it would treat that same text as a standalone message, with no special
leniency invented for it. If I'd quietly patched my own project to route
those two phrases specially, I'd be hiding a real, pre-existing limitation
instead of exposing it -- and the fix would only help my own demo prompts,
not the router itself. I documented it instead, the same way Milestone 35
documented its own router's "puppy" false positive rather than
hand-tuning around it.

**Q: What would you change about this design if the agent needed to
handle sub-tasks that depend on each other (e.g. "compute the price after
a 10% discount, then tell me if that's cheaper than $50")?**
A: Right now every sub-task is executed completely independently -- there's
no way for sub-task 2 to see sub-task 1's actual result, only its own text.
Real dependent multi-step plans need a shared, growing context (each
sub-task's result gets added to the state the next sub-task's planner can
see) and a way to reference "that number" or "the previous answer," which
is a different, harder problem than splitting independent requests apart.
I'd model that as explicit state passed through the sub-task loop rather
than trying to cram it into the decomposer, which should stay focused on
one job: finding sub-task *boundaries*, not resolving cross-task
references.

**Q: Your synthesized final reply just numbers the sub-answers in order.
What's a real limitation of that, and when would it actually matter?**
A: It's a purely mechanical concatenation -- it doesn't try to summarize,
deduplicate, or notice when two sub-answers actually relate to each other
(e.g. if one sub-task's answer directly affects how you'd phrase the
next). For two or three short, genuinely independent sub-tasks like the
ones in my demo, a numbered list is perfectly readable. It would get
noticeably worse for many sub-tasks, or for sub-tasks whose answers are
individually long (like a full RAG answer with citations) -- stacking
several of those verbatim produces a wall of text a user would have to
dig through rather than a clean combined answer. A more sophisticated
version would summarize or format based on how many sub-tasks there are
and how long each individual answer is.
