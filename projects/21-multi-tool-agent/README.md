# Milestone 32: Multi-Tool Agent

**Roadmap requirement (verbatim):** "Multi-tool agent: 2-3 tools, tested
tool selection logic."

This directly extends Milestone 31's single-tool agent. Milestone 31's
`SingleToolAgent` already accepted its one tool as a constructor argument
(deliberately, so it wasn't single-tool *by hard-coding*) — this milestone
is the real proof that design paid off: it adds a second, genuinely
different tool and the one new piece of logic a single-tool agent never
needed, **tool selection** — deciding not just "should I call my one tool"
but "which of my tools, if any, actually fits this message."

## What it does, in plain language

Imagine the same chat assistant from Milestone 31, except it can now do two
different things instead of one:

- Ask it a machine-learning question ("What is overfitting?"), and it calls
  the same real knowledge-base API Milestone 31 built, and replies with a
  grounded answer plus sources.
- Ask it a math question ("What is 12 \* 4?", "Compute (3 + 4) \* 2"), and
  it safely evaluates the arithmetic and replies with the result.
- Ask it something neither tool can help with ("What's the weather in
  Tokyo?"), and it says so honestly, same as before.
- Say hello or thanks, and it replies directly — no tool call, same as
  before.
- Ask it something where both tools' trigger conditions technically match
  (a message that mentions an ML topic keyword *and* contains valid
  arithmetic), and it picks the one tool that's unambiguously right —
  arithmetic — rather than guessing or calling both.

The second tool, a calculator, is deliberately **not** another RAG-flavored
tool — it was picked specifically because its domain (arithmetic over
numbers a user supplies) doesn't overlap at all with the first tool's domain
(retrieval over an indexed text corpus), so the tool-*selection* logic this
milestone is actually about has two genuinely distinguishable cases to tell
apart, not two near-duplicates.

## Architecture

```mermaid
flowchart TD
    U[User message] --> M{"MultiToolPlanner.plan()"}
    M -- "1. valid arithmetic found?<br/>(digit + operator, real ast.parse)" --> ARITH["FunctionCall<br/>name=calculate<br/>{expression}"]
    M -- "2. no arithmetic, but<br/>looks like a question AND<br/>mentions a known ML topic" --> RAGQ["FunctionCall<br/>name=query_knowledge_base<br/>{question, n_results?}"]
    M -- "3. neither" --> DIRECT["DirectReply<br/>no tool call"]

    ARITH --> DISPATCH{"MultiToolAgent.handle()<br/>dispatch by plan.name"}
    RAGQ --> DISPATCH
    DISPATCH -- "calculate" --> CALC["CalculatorTool.call()<br/>ast.parse + closed-grammar<br/>AST-walk evaluator"]
    DISPATCH -- "query_knowledge_base" --> RAG["RagQueryTool.call()<br/>(Milestone 31, unchanged)<br/>real Flask test_client() POST /query"]
    RAG --> API["Milestone 25 RAG API<br/>-> Milestone 19 RagPipeline"]

    CALC --> R["render_final_reply()"]
    API --> R
    DIRECT --> R
    R --> REPLY[Final reply to user]
```

Routing priority is deliberate and tested: a syntactically valid arithmetic
expression (a real `ast.parse` success, not just "contains a digit") is
checked *first* and, if found, wins outright — see
`test_message_with_both_a_math_expression_and_a_topic_keyword_prefers_calculator`
in `tests/test_multi_tool_planner.py` for the exact case this decides.

## Implementation guide

### How to run it

```bash
cd projects/21-multi-tool-agent
python3 -m pytest tests/ -v              # run the test suite
python3 scripts/run_multi_tool_demo.py   # run the real conversation demo
```

The demo builds both real tools (cold-starting the real Milestone 25 RAG app
underneath `RagQueryTool`, same as Milestone 31's demo), sends a fixed
11-message conversation through the agent covering both tools' happy paths,
both tools' real failure paths, the off-topic decline, small talk, and the
math-vs-topic-keyword priority rule, asserts the expected tool was routed to
for every message (raising loudly on any mismatch, same regression
discipline as Milestone 31's own demo script), and writes
`reports/multi_tool_agent_demo_report.json`.

### What was built

- `src/calculator_tool.py` — `CalculatorTool`, the new second tool. Its
  `spec` follows the exact `ToolSpec`/`ToolParameter` contract imported
  unchanged from Milestone 31 (`tool_access.py` wires that import in). The
  real engineering content here is `safe_eval_arithmetic()`: it parses the
  expression with Python's own `ast.parse` and walks the resulting tree,
  allowing **only** a fixed, closed grammar (numeric literals, `+ - * / //
  % **`, unary `+`/`-`, and parenthesized nesting) and rejecting every other
  AST node type by a single fallthrough branch — so a *new* kind of
  expression Python's grammar ever adds is rejected by default (fail
  closed), not silently allowed (fail open). This is the real,
  standard "safe arithmetic evaluator" pattern, reimplemented from scratch
  rather than depending on a third-party package (`asteval`/`simpleeval`
  are not installable in this offline environment — see "Toolchain
  substitution" below) specifically so this project owns and tests every
  line of its own security boundary.
- `src/multi_tool_planner.py` — `MultiToolPlanner`, the new tool-selection
  logic. Reuses Milestone 31's own question-detection and `n_results`-
  extraction functions by importing them (not copying), and adds the one
  genuinely new piece: `_find_arithmetic_expression()`, which extracts a
  candidate arithmetic span from the message and only trusts it once it
  both looks arithmetic (contains a digit and an operator) and really
  parses with `ast.parse` — so a candidate that merely *looks* numeric but
  isn't valid syntax is correctly rejected at the routing stage, before it
  would ever reach `CalculatorTool`.
- `src/multi_tool_agent.py` — `MultiToolAgent`, the generalization of
  Milestone 31's `SingleToolAgent` from "I have one tool" to "I have a
  named set of tools, and I dispatch each planned call to the one whose
  name matches." Includes `UnknownToolError`, raised (not silently
  swallowed) if a planner ever names a tool the agent wasn't given — a real
  internal-consistency guard, not a user-input problem.
- `src/tool_access.py` — the cross-project import wiring for this project,
  following the same flat-module `sys.path`-insert convention every prior
  cross-project import in this repo uses: it imports Milestone 31's own
  `ToolSpec`/`ToolParameter`/`ToolResult`/`RagQueryTool`/`FunctionCall`/
  `DirectReply`/`derive_topic_keywords` **unchanged**, so this project
  extends Milestone 31's project rather than duplicating any of its code.
- `scripts/run_multi_tool_demo.py` — the real, runnable demo described
  above.
- 78 new pytest tests across `tests/test_calculator_tool.py` (34: real
  arithmetic correctness across every supported operator, every division/
  modulo-by-zero case, the exponentiation safety cap, and — the real
  security-boundary proof — 11 distinct malicious/non-arithmetic
  expressions, including a code-execution attempt, attribute-access
  sandbox-escape attempt, list comprehensions, lambdas, and the `bool`-as-
  numeric-literal gotcha, each individually asserted to be rejected),
  `tests/test_multi_tool_planner.py` (19: the extraction function in
  isolation plus the full routing decision table, including the documented
  math-vs-topic priority rule and a regression guard that a bare digit
  mention like "using 20 sources" still routes to the RAG tool, not the
  calculator), and `tests/test_multi_tool_agent.py` (25: 9 fast unit tests
  against fully controlled fake tools — the same pattern Milestone 31's own
  `test_agent.py` uses — covering dispatch correctness, the unknown-tool
  guard, and JSON-serializability, plus 8 real end-to-end tests against the
  actual wired-up `CalculatorTool` + `RagQueryTool` pair, including a
  compact fixed-conversation regression check mirroring the demo script).

### Toolchain substitution (re-checked, same discipline as every prior milestone)

```
$ python3 -c "import simpleeval"  -> ModuleNotFoundError
$ python3 -c "import asteval"     -> ModuleNotFoundError
```
Neither common "safe eval" package is installed, and this account's network
access still doesn't reach PyPI (same unchanged root cause as Milestones
3/5/8-11/13-14/16-18/21-22/26-27/31). This is a case where the substitution
is arguably *more* instructive than the real package would have been: this
project's `safe_eval_arithmetic()` is a from-scratch reimplementation of
exactly the AST-allowlist strategy those packages use internally, built and
tested here line by line rather than imported as a trusted black box.

### Key design decisions

1. **A calculator, not a second RAG-flavored tool.** The roadmap allows
   "e.g. calculator" explicitly, and picking a domain that shares *zero*
   vocabulary or trigger conditions with the RAG tool is what makes the
   tool-*selection* logic (not just the tool contract) genuinely testable —
   two RAG-flavored tools would mostly need a tie-breaker between near-
   identical trigger conditions, which tests the tie-breaker, not real
   domain discrimination.
2. **AST allowlisting over `eval()`, over regex-filtering `eval()`.**
   `eval()` on untrusted text is a textbook code-injection vector, and a
   regex-based "block dangerous-looking substrings" filter is a well-known
   losing game (there are too many ways to spell `__import__`). Parsing to
   a real `ast.Expression` tree and allowing only a closed set of node
   types is the standard, provably-complete defense: anything not on the
   allowlist is rejected, full stop, including AST node types that don't
   exist yet.
3. **A separate resource-exhaustion cap, not just a code-injection cap.**
   `9 ** 9999999` is syntactically 100% safe arithmetic — no code
   execution risk at all — but would still try to compute a number with
   millions of digits, a real denial-of-service vector a pure "block
   dangerous syntax" check wouldn't catch. `safe_eval_arithmetic()` bounds
   both operands of `**` *before* evaluating it, a second, independent
   safety property from the AST allowlist, tested separately.
4. **Arithmetic-detection priority over topic-keyword routing.** A
   syntactically valid arithmetic expression is an unambiguous,
   near-zero-false-positive signal (ordinary English essentially never
   parses as valid Python arithmetic by accident), so it's checked and
   trusted first, before falling back to Milestone 31's question-plus-
   topic-keyword heuristic. This is a real, deliberate, tested priority
   rule, not an accident of code order — see the "both signals present"
   test case in `test_multi_tool_planner.py`.
5. **Extending Milestone 31's classes, not copying them.** `MultiToolAgent`
   and `MultiToolPlanner` are new classes (the shape genuinely changes: one
   tool vs. a named dict of tools), but every piece of Milestone 31's logic
   that didn't need to change — `ToolSpec`/`ToolParameter`/`ToolResult`,
   `RagQueryTool` itself, the question-detection and `n_results`-extraction
   functions — is imported, not duplicated. A bug fixed in Milestone 31's
   `RagQueryTool` automatically benefits this project too.

### A real, honestly-documented limitation found while building this

`_find_arithmetic_expression()`'s extractor works by finding a maximal run
of digit/operator/paren/whitespace characters — any letter breaks the
match. That means arithmetic spelled out across English words is **not**
detected: `"what is 3 plus 4"` and `"10% of 50"` both return `None` from the
extractor (pinned down by
`test_find_arithmetic_expression_known_limitation_english_words_break_the_match`),
even though a human reader would obviously understand both as arithmetic.
This is a genuine, real boundary of a regex/character-class-based extractor,
the same honesty discipline as Milestone 31's own stray-punctuation
limitation — fixing it properly would mean a real natural-language-to-
expression parser (spelled-out numbers, "percent of", operator words), which
is out of scope for this milestone's actual deliverable (tool selection
between tools that both already have real, working implementations).

## Interview prep

**Q1: Why build a second, hand-rolled "safe eval" instead of just calling
Python's `eval()` with some input filtering?**
> `eval()` runs arbitrary Python, full stop — there's no filter you can put
> in front of a string that reliably tells "is this just arithmetic" from
> "is this a disguised `__import__('os').system(...)` call," because Python
> lets you spell dangerous things an enormous number of ways. The reliable
> fix is to never let arbitrary code reach the interpreter's `exec`/`eval`
> machinery at all: parse the text into an AST and only walk node types you
> explicitly allow. I built that from scratch here specifically so I could
> test every line of the security boundary myself rather than trust a
> library's claims — and it caught a second, different risk along the way:
> even 100% "safe" arithmetic like `9 ** 9999999` can exhaust memory, so I
> added a separate operand-size cap for that.

**Q2: How did you decide which tool to route a message to when more than
one *could* apply?**
> I picked a routing priority and tested it explicitly rather than leaving
> it as an accident of if/elif order. A syntactically valid arithmetic
> expression is checked first, because it's a very low-false-positive
> signal — real English prose almost never accidentally parses as valid
> Python arithmetic. Only if that check comes back empty do I fall back to
> the ML-topic-keyword question check from the single-tool version. I wrote
> a test with a message that technically satisfies both triggers
> ("overfitting is interesting, what is 2 + 2?") specifically to pin that
> priority down, so a future change can't silently flip it without failing
> a test.

**Q3: What's the actual difference between `SingleToolAgent` (Milestone 31)
and `MultiToolAgent` here?**
> Milestone 31's agent already took its tool as a constructor argument
> instead of hard-coding it, but its loop only ever called `self._tool` —
> it never actually looked at which tool a plan named. `MultiToolAgent`
> holds a dict of tools keyed by name and dispatches each planned call to
> the matching entry, which is the one genuinely new behavior a multi-tool
> agent needs. Everything else — plan, validate, execute, render, return a
> full audit trail — is unchanged, because that part of the design was
> already tool-agnostic.

**Q4: How do you test that a security boundary (the calculator's AST
allowlist) actually works, rather than just testing the happy path?**
> I wrote one test per class of dangerous construct I could think of —
> function calls, attribute access, comprehensions, lambdas, boolean
> comparisons, string concatenation, name lookups, and the `bool`-as-number
> gotcha — and asserted each one is rejected, not just that normal
> arithmetic is accepted. A security boundary that's only tested on
> legitimate input tells you nothing about whether it actually holds; it's
> the deliberately adversarial test cases that prove the allowlist design
> (reject everything not explicitly permitted) is actually doing its job.

**Q5: What's a real limitation of your tool-selection logic, and why didn't
you fix it?**
> My arithmetic extractor only recognizes symbolic math — digits and
> operator characters — not arithmetic spelled out in words, so "what is 3
> plus 4" doesn't get routed to the calculator even though it obviously
> should be. I documented it with a named, pinned regression test instead
> of either hiding it or trying to patch it with more regex special-casing.
> Actually fixing it properly needs a real small NLU layer for number words
> and operator phrases, which is a different, bigger piece of work than
> this milestone's actual goal — proving tool selection works between two
> tools that already exist and work.

**Q6: If you added a third tool next, what would you change?**
> The planner's `plan()` method currently has two explicit, hand-written
> routing checks (arithmetic, then ML-topic). A third tool with its own
> non-overlapping domain would add a third check in that same if/elif
> chain — the `MultiToolAgent` dispatch side wouldn't need to change at
> all, since it already dispatches generically by tool name from a dict. If
> I expected to keep adding tools indefinitely, I'd refactor the planner
> into a list of (detector, tool_name, argument-extractor) rules evaluated
> in priority order instead of hand-written if/elif branches — but with
> just two or three tools, the explicit version is still more readable than
> the abstraction would be.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. `cd projects/21-multi-tool-agent && python3 -m pytest tests/ -v` and
   confirm you see `78 passed`.
2. Run `python3 scripts/run_multi_tool_demo.py` and read
   `reports/multi_tool_agent_demo_report.json`. Find the turn for
   `"overfitting is a thing, what is 9 ** 9999?"` — which tool got called,
   and why did it fail even though the routing decision itself was correct?
3. Open `src/calculator_tool.py`'s `_safe_eval_node()` function. Try adding
   a test for an expression using Python's `|` (bitwise or) or `&` (bitwise
   and) operator — predict whether it's accepted or rejected before running
   it, then verify.
4. In `src/multi_tool_planner.py`, find
   `test_message_with_both_a_math_expression_and_a_topic_keyword_prefers_calculator`
   in the test file. Try changing the priority order in `plan()` (check the
   ML-topic branch before the arithmetic branch) and re-run the tests —
   which test fails, and does that match what you'd expect?

Report back in chat what you found for #2 and #4 — that's what gets logged
in `LEARNING_VERIFICATION.md` as actually verified by you.
