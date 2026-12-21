# Milestone 35 — Agent + RAG integration: tested end-to-end

## What this is, in plain language

The roadmap item for this milestone is "an agent that uses the Phase 2 RAG
pipeline as one of its tools, tested end-to-end." Here's the honest
accounting, up front: **that integration already existed** before this
milestone started. `RagQueryTool` (Milestone 31) wraps the real,
unmodified Milestone 25 Flask API via a real `test_client()` call -- not a
mock -- and every multi-tool agent since (Milestones 32, 33, 34) already
uses it as one of the agent's real tools. Re-wiring something that already
works just to have "new code" for this milestone would be busywork, not
engineering.

So this project does the thing that genuinely *was* missing: it treats the
agent-RAG integration as its own first-class subject, with a dedicated
test suite and a real benchmark, instead of only exercising it as a side
effect of testing something else (tool selection in Milestone 32, retry
logic in Milestone 34). Concretely, this project:

1. **Tests the routing boundary end-to-end, not just the pipeline's own
   guardrail.** Milestone 29 asks "once the RAG pipeline is asked an
   out-of-domain question, does *it* refuse to answer?" This project asks
   the layer above that: "does the agent's planner even call the real RAG
   tool for an out-of-domain question in the first place?" Those are
   different guarantees, from different components, and testing the
   second one against the full, real, hand-labeled in-domain/out-of-domain
   query set (`projects/18-rag-guardrails/data/guardrail_eval_queries.py`)
   found a real bug (next section).
2. **Proves the agent is a transparent pass-through to the real RAG API.**
   For a sample of real questions, calling `RagQueryTool` directly and
   calling it through the full agent graph produce byte-identical
   answers/sources/grounded results.
3. **Measures real, wall-clock latency** for the full
   agent-calls-real-RAG-API path -- not an estimate -- and reports it
   alongside the calculator path for contrast (see
   `reports/integration_benchmark.json`).
4. **Exercises a realistic mixed multi-turn session** (RAG questions,
   calculator questions, and plain chit-chat interleaved), verified
   turn-by-turn.

### A real bug this testing found and fixed

Running the full, real in-domain query set (16 hand-labeled questions)
through the agent end-to-end -- something no earlier milestone's test
suite happened to do -- surfaced a real routing gap: three genuinely
in-domain questions ("What is a text *embedding*...", "...two *embedding*
vectors...", "...just be *embedded* all at once?") were silently routed to
`DirectReply` instead of the real RAG tool.

The cause: the planner's topic-keyword matcher (`_mentions_known_topic` in
`projects/20-tool-using-agent-basics/src/function_calling.py`) does a plain
substring check against keywords *derived from the corpus's own document
titles* (`derive_topic_keywords()` → `{"embeddings", "overfitting",
"rag", ...}`). The corpus document is titled "Embeddings" (plural), so the
derived keyword is `"embeddings"` -- which is **not** a substring of a
user's singular `"embedding"`. Real users don't reliably match a corpus
title's exact grammatical number, so this was a real, user-facing gap, not
a contrived edge case.

**Fixed at the source**, in `function_calling.py`'s `_mentions_known_topic`
(the one function every agent since Milestone 31 shares, via the unbroken
`tool_access.py` → `graph_access.py` → `recovery_access.py` →
`integration_access.py` import chain documented below): a new
`_singular_variant()` helper strips one trailing `"s"` off a keyword at
least 4 characters long and matches either form. It's deliberately narrow
(not a real stemmer, no dependency) -- just enough to close the specific,
demonstrated gap. A regression test was added directly to Milestone 20's
own test suite (`test_singular_form_of_a_plural_corpus_keyword_still_
routes_to_tool`), and the **entire repo's** test suite (24 projects, 1,014
tests total, including this project's own 56) was re-run afterward to
confirm the fix didn't change any other project's behavior -- the same
fix-at-the-source-then-verify-the-whole-repo discipline Milestone 34
established for its own cross-milestone bug. Result: routing accuracy on
the real in-domain query set went from 13/16 (81.25%) to 16/16 (100%); see
`reports/integration_benchmark.json`.

## Architecture

```mermaid
flowchart TD
    subgraph M24["Milestone 35 (this project) — dedicated verification layer"]
        direction TB
        E2E["tests/test_agent_rag_integration_e2e.py<br/>(routing boundary, consistency, multi-turn)"]
        BENCH["scripts/run_integration_benchmark.py<br/>(real latency + routing-accuracy numbers)"]
    end

    subgraph M34["Milestone 34 graph (reused unchanged)"]
        direction TB
        plan[plan] -->|DirectReply| direct[direct_reply]
        plan -->|FunctionCall| exec[execute_tool]
        exec -->|retry / fallback / render| render[render / fallback]
    end

    subgraph Tools["Real tools (Milestones 20–21, unchanged)"]
        direction TB
        CALC[CalculatorTool]
        RAGTOOL["RagQueryTool<br/>(Flask test_client → real app)"]
    end

    subgraph API["Milestone 25 RAG API (unchanged)"]
        direction TB
        FLASK["POST /query<br/>(rate limiting, logging, Pydantic validation)"]
        PIPE["Milestone 19 RagPipeline<br/>(retrieve → generate → grounded?)"]
        VDB["Milestone 17 vector store<br/>(5-document ML corpus)"]
        FLASK --> PIPE --> VDB
    end

    E2E -->|invokes| M34
    BENCH -->|invokes, times| M34
    exec --> CALC
    exec --> RAGTOOL
    RAGTOOL -->|real HTTP-shaped call| FLASK
```

The only genuinely new runtime code in this project (`integration_access.py`,
`integration_metrics.py`) sits *above* the existing, unchanged
plan → execute_tool → render graph -- it drives that graph and measures
what comes out, it doesn't change how the graph works. The one real change
to pre-existing code is the one-function, test-covered fix described above.

## Implementation guide

### Run it

```bash
cd projects/24-agent-rag-integration
python3 -m pytest tests/ -v            # 56 tests
python3 scripts/run_integration_benchmark.py   # writes reports/integration_benchmark.json
```

No API keys, no network calls outside this machine, no paid services --
`RagQueryTool` calls the real Flask app in-process via `test_client()`,
exactly as every prior agent milestone does.

### Key design decisions and trade-offs

- **Reuse the hand-labeled query set, don't write a second one.**
  `guardrail_eval_queries.py` (Milestone 18/29) is reused unchanged as this
  project's own routing-boundary fixture. Writing a second, separately
  curated in-domain/out-of-domain list for this milestone would create two
  places for the "what counts as in-domain" definition to drift apart,
  with no real benefit -- the question this project asks (does the agent
  route it to the tool?) is legitimately answerable against the exact same
  labeled set Milestone 29 uses for its own, different question (does the
  pipeline refuse it?).
- **Direct-vs-routed consistency check, not just "it returns something."**
  `test_agent_routed_rag_answer_matches_direct_tool_call` asserts the
  agent-routed answer/sources/grounded fields are *exactly* equal to a
  direct `RagQueryTool.call()` for the same question. This is only valid
  because the whole stack is deterministic (no sampling/temperature
  anywhere) -- the same property Milestones 18/19 already document and
  rely on for their own determinism tests.
- **Nearest-rank percentiles via `math.ceil`, not `round()`.** An early
  draft of `integration_metrics.percentile()` used `round()` to turn a
  fractional rank into an index, which happened to be wrong for several of
  this module's own unit tests (`percentile([10,20,30,40,50], 50)` gave
  `20.0` instead of the textbook `30.0`), because Python's `round()` is
  round-half-to-even ("banker's rounding"): `round(2.5) == 2`, not `3`.
  Fixed with `math.ceil`, which matches the standard nearest-rank
  definition this module's tests hand-verify against. Caught by the unit
  tests before this project's README was even written -- a small, concrete
  example of why pure helper functions get their own direct tests instead
  of only being exercised indirectly through the bigger end-to-end suite.
- **Real latency, deliberately loose bounds.** `test_real_latency_is_
  measured_and_bounded` asserts no pathological hang (every call finishes
  within one retry's timeout budget) and that the calculator path is, on
  average, at least as fast as the real RAG path (a genuine structural
  expectation -- the calculator never touches the Flask/RAG stack) -- not a
  tight millisecond SLA that would flake on a slower CI machine. The real
  numbers this run produced (in-process Flask `test_client()`, no real
  network hop) are in `reports/integration_benchmark.json`: RAG-path mean
  ≈1.8ms, calculator-path mean ≈0.1ms. A real deployed RAG API behind
  actual network I/O and a real LLM call would be far slower in absolute
  terms; this benchmark's value is the *shape* (RAG meaningfully slower
  than calculator, routing accuracy, no hangs), not these specific
  millisecond figures.

## Interview prep

**Q: Walk me through how you verified your agent's RAG integration
actually works, beyond "it ran without crashing."**
A: I split it into three separable claims and tested each one directly.
First, routing: does the planner send the right questions to the RAG tool
and only those? I ran the full hand-labeled in-domain/out-of-domain query
set through the real agent graph and asserted on which tool actually got
called. Second, correctness: does going through the agent change the
answer at all? I compared the agent-routed result against calling the tool
directly for the same question and asserted exact equality on the parts
that matter -- answer, sources, grounded flag. Third, latency: I measured
real wall-clock time for both paths so I'd have actual numbers instead of
a guess, and asserted a loose "no pathological hang" bound rather than a
tight SLA that would flake.

**Q: You found a routing bug. How did you find it, and why hadn't earlier
tests caught it?**
A: I ran the complete real in-domain query set through the full agent
end-to-end, which no earlier milestone's test suite had done -- Milestones
32-34 mostly reused a handful of representative questions to test retry
and graph-wiring logic, not the full labeled set. Three questions about
embeddings were silently answered without ever calling the RAG tool. I
traced it to the keyword matcher doing a plain substring check against
`"embeddings"` (derived from the corpus document's title, which is
plural), which a singular `"embedding"` in a real question never matches.

**Q: Why fix it at the source instead of adding a workaround in your own
project?**
A: Every agent since Milestone 31 shares that one function through an
unbroken import chain. Papering over it in my own project's wiring module
would leave the actual bug live for every other caller -- including
production code I'm not even looking at in this exercise -- and anyone
reading `function_calling.py` directly would still hit it. I fixed the one
shared function, added a regression test right next to the function it
protects, and then re-ran the whole repo's test suite -- not just my own
project's -- to make sure the fix was actually safe everywhere it's used.

**Q: Your test compares the agent's answer to a direct tool call and
expects them to match exactly. Would that still be a valid test if the
system used a real hosted LLM instead of this deterministic router?**
A: Not as written -- with real sampling/temperature, two calls to the same
underlying LLM won't be byte-identical even for the same input, so an
exact-equality assertion would be flaky by design. I'd replace it with
something that checks for consistency at the right granularity instead:
same tool selected, same sources retrieved (retrieval itself can still be
deterministic even if generation isn't), and a semantic-similarity or
grounding check on the generated text rather than string equality.

**Q: How would you extend this latency benchmark to be meaningful for a
real, network-deployed version of this service?**
A: Right now `RagQueryTool` calls Flask's `test_client()`, which never
leaves the process -- no real socket, no real network latency, no real
LLM inference time. The benchmark's current numbers measure the
in-process plan/execute/render overhead, which is genuinely useful to know
is small and not a bottleneck, but it isn't end-user latency. For a real
deployment I'd run the same benchmark script against a real HTTP endpoint
(swap `test_client()` for a real `requests`/`httpx` call) and against the
real generation backend, then report p50/p95/p99 under concurrent load,
not just sequential calls -- which is exactly what Milestone 44's
dedicated load/stress-test roadmap item covers.

**Q: What's the one thing about this integration you'd flag as a known
limitation rather than claim is fully solved?**
A: The planner's topic-routing is still a keyword-overlap heuristic, not
real semantic understanding -- the "puppy" query in
`guardrail_eval_queries.py` ("train my new puppy to stop barking") still
coincidentally clears the keyword bar and reaches the real RAG tool even
though it's clearly out-of-domain. I fixed the specific singular/plural
gap I found evidence for, but I didn't try to make the heuristic
bulletproof, because doing that by hand-tuning against this one failing
example would just be overfitting the router to my own test set instead of
building something that generalizes. That's an honest, documented gap, the
same way Milestone 29 documents it for the pipeline layer.

## Honesty notes (same discipline as every prior milestone)

- This project did **not** rebuild the agent, the planner, the tools, or
  the RAG API -- all reused unchanged via `integration_access.py`'s
  wiring, exactly like Milestones 22-34 reuse each other.
- The one real code change to pre-existing logic is the minimal,
  test-covered `_singular_variant` fix described above -- not a rewrite of
  the routing logic, and not a change to any other project's files.
- The puppy-query routing false-positive is reported, not hidden or
  "fixed" by over-tuning a heuristic against one known example.
- Latency numbers in `reports/integration_benchmark.json` are real but
  measure an in-process call path (`test_client()`), not a real network
  deployment -- stated explicitly above and in the benchmark script's own
  docstring, not glossed over.
