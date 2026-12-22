# Milestone 37 — Memory/state for agents: short-term conversational context

## What this is, in plain language

Every agent built so far (Milestones 31-36) is **stateless between turns**:
each message is handled completely on its own, with no memory of anything
said earlier in the conversation. That works fine for one-off questions,
but it breaks the moment a real conversation happens naturally -- a person
asks "what's 5 + 3?", gets "8", and then says "multiply **that** by 2."
Every prior agent in this repo would have no idea what "that" refers to.

This milestone adds exactly that missing piece: a small, explicit
**conversation memory** that remembers two things across turns --

1. the numeric result of the most recent successful calculator call, and
2. the question text of the most recent successful knowledge-base lookup,

-- plus a `ConversationalAgent` that uses that memory to rewrite a
follow-up message like "multiply that by 2" or "tell me more about that"
into a plain, self-contained message *before* handing it to Milestone 36's
unchanged `PlanningAgent`. And because real conversations end and new ones
start, there's an explicit, tested `reset()` that wipes all of that context
back to zero.

**Honest scope, stated up front (same discipline as every prior
milestone):** there's still no hosted LLM available in this offline
environment, so reference resolution here is a small, fixed set of
regex-matched English phrasings ("multiply that by X", "add X to that",
"tell me more about that", ...) -- not a general-purpose coreference
resolver. A phrasing outside that set (e.g. "what's double that?") is
correctly *not* recognized as a reference and passes through unresolved,
exactly like every other rule-based routing decision in this repo. This is
a deliberately scoped, tested memory layer, not a claim of full natural-
language understanding.

## Architecture

```mermaid
flowchart TD
    U1["Turn 1 user message:<br/>'5 + 3'"]
    U2["Turn 2 user message:<br/>'multiply that by 2'"]

    subgraph M26["Milestone 37 (this project)"]
        direction TB
        MC["_missing_context_reply()<br/>'that'/'it' used but nothing<br/>to resolve against yet?"]
        RR["reference_resolution.py<br/>resolve_numeric_reference()<br/>resolve_topic_reference()"]
        MEM[("ConversationMemory<br/>last_numeric_result<br/>last_topic_question<br/>turns[] history")]
        CA["ConversationalAgent.send()"]
    end

    subgraph M36["Milestone 36 (reused unchanged)"]
        PA["PlanningAgent.run()"]
    end

    U1 --> CA
    CA -->|"no reference in 'that' message"| RR
    RR -->|"unchanged: '5 + 3'"| PA
    PA -->|"'5 + 3 = 8.0'<br/>tool=calculate"| CA
    CA -->|"numeric_result=8.0"| MEM

    U2 --> CA
    CA --> MC
    MC -->|"has prior result -- continue"| RR
    MEM -.->|"last_numeric_result=8.0"| RR
    RR -->|"rewritten: '(8.0) * (2)'"| PA
    PA -->|"'(8.0) * (2) = 16.0'"| CA
    CA -->|"numeric_result=16.0, overwrites memory"| MEM

    RESET(["agent.reset()"]) -.->|"clears everything"| MEM
```

Nothing inside `M36` (the `PlanningAgent`, the task decomposer, the
error-recovery graph, the tools) is modified -- this project only decides
*what message to send it*, and reads back a small amount of information
from its reply (the final tool name and reply text) to update memory for
the next turn.

## Implementation guide

### Files

- `src/conversation_memory.py` -- `ConversationMemory` (the state itself:
  `last_numeric_result`, `last_topic_question`, full `turns` history) and
  `ConversationTurn` (one turn's full record, including whether it was
  reference-resolved). `reset()` clears everything.
- `src/reference_resolution.py` -- pure functions, no state: given a
  message and the current memory values, decide whether it's a known
  "that"/"it" follow-up phrasing and, if so, rewrite it into a plain,
  resolvable message (an arithmetic expression, or the prior question
  text).
- `src/conversational_agent.py` -- `ConversationalAgent`, the thin
  orchestration layer: on each `send()`, resolve references (or explain
  why it can't, if the user is clearly trying to refer back to something
  that doesn't exist yet), run the (possibly rewritten) message through
  `PlanningAgent.run()` unchanged, and update memory from the outcome.
- `src/memory_access.py` -- the cross-project import wiring (same
  `sys.path`-insert convention every milestone since 19 uses), re-exporting
  Milestone 36's `PlanningAgent` and the real tools.
- `scripts/run_memory_demo.py` -- a real 9-turn conversation (numeric
  carry-over across an unrelated RAG turn, topic carry-over, a missing-
  context case, and a `reset()` mid-conversation), writing the full
  transcript to `reports/memory_demo_report.json`.

### Running it

```bash
cd projects/26-agent-memory
python3 -m pytest tests/ -v          # 53/53 passing
python3 scripts/run_memory_demo.py   # real 9-turn transcript
```

### Key design decisions and trade-offs

- **Rewrite the message, don't teach the planner about memory.** Milestone
  36's `PlanningAgent`/`MultiToolPlanner` only ever look at one message's
  literal text (`_find_arithmetic_expression`, `_mentions_known_topic`).
  Rather than threading memory state through that routing logic (which
  every earlier milestone's test suite already pins exactly as it is),
  this project rewrites "multiply that by 2" into the plain arithmetic
  expression `"(8.0) * (2)"` *before* it ever reaches the planner. A
  rewritten message is indistinguishable from one a user could have typed
  directly, so the entire Milestone 31-36 stack keeps working completely
  unmodified.
- **Memory fields persist until overwritten by a new result of that same
  kind, not after every turn.** If a user asks "5 + 3", then "what is
  overfitting?", then "multiply that by 2", the "that" should still mean
  8 -- the RAG turn in between is a different kind of context and
  shouldn't silently erase the still-relevant numeric one. Tested directly
  in `test_conversation_memory.py::test_a_turn_with_no_numeric_result_
  does_not_clear_a_prior_one` and
  `test_conversational_agent.py::test_an_unrelated_rag_turn_does_not_
  erase_the_numeric_context`.
- **A reference with nothing to resolve against gets an explicit, direct
  reply instead of being handed to the planner anyway.** Sending an
  unresolved "multiply that by 2" straight to `PlanningAgent` would
  produce a confusing generic "I don't understand" reply with no
  indication of *why*. `_missing_context_reply()` checks this case first
  (using the real `resolve_numeric_reference`/`resolve_topic_reference`
  pattern match itself, with a dummy value, not just a loose keyword
  check -- see `conversational_agent.py`) and gives a direct, honest
  explanation instead.
- **Topic follow-up re-asks the exact prior question**, rather than
  attempting to synthesize a new one. "Tell me more about that" becomes
  the literal prior question text (e.g. `"What is RAG?"`) run back through
  the same RAG tool. This is a deliberately simple, correct stand-in for
  "elaborate on the previous topic" given there's no LLM available to
  generate a genuinely different follow-up question -- documented here
  rather than oversold as true elaboration.
- **Order-sensitive operations are resolved correctly, not just
  textually.** "Subtract 3 from that" must become `last - 3`, not
  `3 - last`; "divide that by 4" must become `last / 4`, not `4 / last`.
  Every pattern in `reference_resolution.py` is built so `resolve_numeric_
  reference` always evaluates as `(last_value) <op> (operand)`, with a
  dedicated regression test
  (`test_resolved_expression_evaluates_to_the_right_value`) checking the
  actual numeric outcome, not just that *some* expression string comes
  back.

### A real, honest finding from building the demo

Running the real demo surfaced a pre-existing routing gap, not introduced
by this milestone: `"What is a vector database?"` does **not** route to
`query_knowledge_base` through the unchanged Milestone 31/32 router (it
falls through to a generic `DirectReply`), while `"What is RAG?"` and
`"What is an embedding?"` do. Reproduced directly against the unmodified
`PlanningAgent` (bypassing this project's memory layer entirely) to confirm
it isn't something this milestone's reference resolution introduced:

```
>>> PlanningAgent().run("What is a vector database?").subtask_results[0].tool_name
None
>>> PlanningAgent().run("What is RAG?").subtask_results[0].tool_name
'query_knowledge_base'
```

This is the same class of keyword-derivation gap Milestone 35 found and
fixed for a *different* phrase ("embeddings" vs. "embedding"); this one is
left as a documented, honest limitation of the underlying router rather
than special-cased here, and the demo script uses `"What is RAG?"` instead
so the topic-carry-over demonstration itself isn't obscured by an unrelated
pre-existing bug.

## Real test output

```
$ python3 -m pytest tests/ -v
...
53 passed in 2.57s
```

- `test_conversation_memory.py` (9 tests): fresh-memory defaults,
  numeric/topic turns updating the right field, a non-matching turn *not*
  clearing an existing field, overwrite-on-new-result, the
  `was_reference_resolved` flag, `to_dict()`, and `reset()` (including that
  memory is fully usable again immediately afterward).
- `test_reference_resolution.py` (24 tests): every supported numeric
  phrasing (including case-insensitivity and a negative starting value),
  the subtract/divide operand-order regression check, "no prior value"
  and "unrecognized phrasing" returning `None`, every supported topic
  phrasing, and the two `looks_like_*_followup` cue-detection helpers.
- `test_conversational_agent.py` (14 tests, against the real `CalculatorTool`
  + `RagQueryTool` stack): ordinary messages pass through byte-for-byte
  unmodified, a numeric follow-up resolves correctly, a *chain* of
  follow-ups keeps resolving against the latest result, an unrelated RAG
  turn in between doesn't erase numeric context, missing-context replies
  for both kinds of reference, a topic follow-up re-asks the exact prior
  question, and `reset()` genuinely clears both kinds of context and
  leaves the agent fully usable afterward.

**Repo-wide verification:** `python3 scripts/ci_check.py` -- all 26
projects' lint + tests pass (1,107 tests total, up from 1,054 before this
milestone), repo-wide secret scan clean.

## Skills covered

Short-term conversational state design (what to remember, what triggers an
update vs. a clear), rule-based reference/anaphora resolution as message
rewriting rather than router modification, designing an explicit and
*tested* reset boundary for conversational state, order-sensitive operator
handling in a generated expression, and the discipline of reproducing a
newly-surfaced limitation against the *unmodified* lower layer before
concluding it isn't a regression this milestone introduced.

## Interview prep

**Q1: How did you design "memory" for an agent that doesn't have access to
an LLM with a context window?**
A: I scoped it down to exactly what the roadmap milestone asked for --
short-term conversational state, not a general memory system. Concretely,
that's two small fields: the last successful calculator result and the
last successful knowledge-base question, both held in a plain
`ConversationMemory` object for the lifetime of one conversation. A
follow-up message is detected with a small set of regex patterns and
*rewritten* into a self-contained message using that remembered state,
then handed unchanged to the existing planner. The planner itself never
needs to know memory exists.

**Q2: Why rewrite the message instead of passing memory into the routing
logic directly?**
A: The routing logic in Milestones 31-32 already has a full, tested
contract: given one message's literal text, decide which tool (if any)
applies. Threading memory state into that function would mean re-testing
and re-reasoning about every existing routing decision. Instead, I treat
memory resolution as a pre-processing step that produces an ordinary
message -- "multiply that by 2" becomes "(8.0) * (2)" -- which the
unmodified router handles exactly as it always has. That kept every
earlier milestone's test suite valid without touching a line of it.

**Q3: What was the trickiest part of the reference-resolution regexes, and
how did you test for it?**
A: Operand order for non-commutative operations. "Subtract 3 from that"
has to become `last - 3`, and "divide that by 4" has to become `last / 4`
-- it's easy to accidentally reverse the operands and get a plausible-
looking but wrong expression. I designed every pattern so the evaluator
always applies `(last_value) <op> (operand)` in that fixed order, and wrote
a dedicated test that actually evaluates the resulting expression and
checks the number, not just that a string came back.

**Q4: How do you decide whether a turn should update memory, and does a
turn that doesn't touch a given field erase it?**
A: No -- a field only updates when a turn actually produces a new result
of that kind. If you ask a calculator question, then a knowledge-base
question, then come back to "multiply that by 2", the "that" should still
resolve to the calculator result from two turns ago, not get wiped out by
the knowledge-base turn in between. I tested that explicitly, both at the
`ConversationMemory` level and through a full `ConversationalAgent`
conversation with a RAG turn sandwiched in the middle.

**Q5: What happens if someone says "multiply that by 2" as the very first
message, with nothing to refer back to?**
A: I treat that as a distinct case from "no reference at all." The
resolver recognizes the arithmetic-follow-up *shape* of the message even
without a prior value, and in that case the agent gives a direct,
honest explanation -- "I don't have a previous calculation result... ask a
calculation once before referring back to 'that'" -- rather than either
crashing or silently forwarding a broken expression to the calculator tool
and getting a confusing parse error back.

**Q6: How did you verify `reset()` actually works, beyond "the field looks
empty afterward"?**
A: Two layers. First, a unit test on `ConversationMemory.reset()` directly:
clears both fields and the turn history. Second, and more important, an
end-to-end test on `ConversationalAgent`: build up real context (ask a
calculation, establish a result), call `reset()`, then send the *exact
same* follow-up message that worked a moment ago ("multiply that by 2")
and assert it now gets the missing-context reply instead of a resolved
answer -- proving the reset isn't just clearing a field nothing else reads
but is actually observable in the agent's real behavior.
