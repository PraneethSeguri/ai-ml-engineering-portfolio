# Milestone 34 — Agent error recovery: inject failures, verify retry and fallback

## What this is, in plain language

Milestone 33 gave the agent one retry path: if a tool call *raised an
exception*, the graph would retry it a few times and then give up with a
generic "I couldn't get an answer" message. That's realistic for one kind
of failure -- a tool that crashes outright -- but a real production agent
has to survive more than that. Two failure modes Milestone 33 explicitly
left undone:

- **A tool that hangs.** It doesn't crash, it doesn't return -- it just
  never finishes, because a downstream dependency is slow or stuck. If you
  only wait for an exception, you wait forever.
- **A tool that "succeeds" with garbage.** It returns normally, with no
  error, but the thing it hands back is missing a field or the wrong shape
  -- a calculator answer with no numeric result, a search result whose
  `sources` field isn't a list. If you only check "did it throw," you'll
  happily hand a broken answer to the end user.

This milestone builds a real wall-clock **timeout** around every tool call
(so a hang gets caught, not waited out) and a real **output-schema
validator** per tool (so a malformed-but-exception-free response gets
caught too), and feeds both into the same retry loop Milestone 33 already
had. It also changes what happens once retries run out: instead of a
generic apology, the agent now **falls back** to a pre-written,
tool-specific degraded response ("the calculator is temporarily
unavailable...") -- a real, observable difference from just giving up, and
one this project's tests check for directly.

Building and testing this surfaced a real bug in a much earlier milestone:
running a tool call in a worker thread (to enforce the timeout) broke
Milestone 17's SQLite-backed vector store, because SQLite connections are
tied to the thread that created them by default. That bug is fixed here
(`projects/07-vector-db-chunks/src/chroma_store.py`, `check_same_thread=False`
plus a shared lock) and explained in detail below -- a good example of why
"inject real failures and actually run the thing" catches problems that
reading the code never would.

## Architecture

```mermaid
flowchart TD
    START([START]) --> plan[plan]
    plan -->|DirectReply| direct_reply[direct_reply]
    plan -->|FunctionCall| execute_tool[execute_tool]

    execute_tool -->|ok, or fatal<br/>non-retryable error| render[render]
    execute_tool -->|retryable error,<br/>attempts < max_retries| execute_tool
    execute_tool -->|retryable error,<br/>retries exhausted| fallback[fallback]

    direct_reply --> END1([END])
    render --> END2([END])
    fallback --> END3([END])

    subgraph execute_tool_detail [" inside execute_tool "]
        direction TB
        call["call_with_timeout(tool, args, timeout_seconds)"] --> classify{classify result}
        classify -->|raised exception| transient["error = 'transient: ...'"]
        classify -->|ToolTimeoutError| timeout["error = 'timeout: ...'"]
        classify -->|ok=True but<br/>fails schema check| invalid["error = 'invalid_output: ...'"]
        classify -->|ok=True, valid| success["ok=True"]
        classify -->|ok=False,<br/>e.g. division by zero| fatal["error = 'unknown_tool: ...' etc<br/>(no recognized prefix)"]
    end
```

Three failure classes feed the retry loop: `transient:` (an exception),
`timeout:` (the call didn't finish in time), `invalid_output:` (it
finished, reported success, but the output is malformed). Anything else --
most notably a deterministic tool-reported failure like division by zero,
or the planner naming a tool that doesn't exist -- is **fatal**: it goes
straight to `render` on the very first attempt, because retrying it can
never succeed (exactly Milestone 33's existing rule, unchanged).

## Implementation guide

### Run it

```bash
cd projects/23-agent-error-recovery
python3 -m pytest tests/ -v
```

All 39 tests pass (`output_validation`: 16, `timeout_wrapper`: 6,
`recovery_graph`: 17).

### Key design decisions and trade-offs

**Timeout enforcement runs in a worker thread, not the tool's own code.**
`src/timeout_wrapper.py`'s `call_with_timeout()` submits `tool.call(...)`
to a shared `ThreadPoolExecutor` and calls `future.result(timeout=...)`.
This is the standard way to add a timeout around code you don't control
and can't modify -- a real agent calling a third-party tool can't assume
that tool implements its own timeout. The honest trade-off, documented in
the module and tested directly
(`test_abandoned_worker_keeps_running_in_background`): Python cannot
forcibly kill a running thread, so a call that times out keeps running in
the background until it finishes on its own; its result is simply
discarded. A hard kill would need a separate process, which is out of
scope for a free, local, single-process project.

**Output validation only runs on `ok=True` results.** A tool that already
reported `ok=False` already produced a `ToolResult.error`; re-validating
its (irrelevant) `output` dict would be pointless. The validator is purely
a second check on the "this looked successful" path.

**Fallback is a separate node from `render`, not a flag on it.**
Milestone 33's `render_node` formats *any* non-ok result the same way:
`"I couldn't get an answer: {error}"`. If `fallback_node` reused `render`,
every carefully-written, tool-specific fallback message would get
overwritten by that generic string. Routing `fallback -> END` directly
(bypassing `render` entirely) is what makes "fell back gracefully" and
"gave up with a raw error" two genuinely different, independently testable
outcomes (`test_fallback_message_is_tool_specific_not_generic` asserts the
generic string never appears in a fallback reply).

**The real bug this surfaced: SQLite connections are thread-affine.**
`RagQueryTool` ultimately calls into Milestone 17's `ChromaLikeClient`,
which opens one `sqlite3.Connection` when the client is constructed
(normally on the main thread). Once tool calls started running inside
`call_with_timeout`'s worker thread, every RAG query failed with
`sqlite3.ProgrammingError: SQLite objects created in a thread can only be
used in that same thread` -- a real, reproducible failure, not a flaky
test. The fix: open the connection with `check_same_thread=False` (which
tells SQLite "I know what I'm doing, let other threads touch this
connection too") and add one `threading.Lock` shared by the client and
every `Collection` it hands out, so two threads can never *use* the
connection at the exact same instant even though either one is now allowed
to. This portfolio never issues two tool calls concurrently -- every agent
built so far calls tools one at a time and waits -- so the lock is a
correctness safety net for the future, not a fix for an observed race.
Full repo-wide regression check after the fix: **957 tests passing across
all 23 projects**, including Milestone 7's and 17's own suites, which
exercise `chroma_store.py` directly.

**Only two failure classes are injected via real timing/bad data, not
mocks.** `SlowThenFastTool`/`AlwaysSlowTool` use a real `time.sleep()` past
the real configured timeout -- `test_timeout_is_enforced_preemptively_not_
after_the_full_delay` measures real wall-clock elapsed time to prove the
graph didn't just wait out the slow call. `BadOutputThenGoodTool`/
`AlwaysBadOutputTool` return real, malformed `ToolResult` payloads built
by hand, exercising the real `output_validation.py` validators rather than
a mock that "fails" by fiat.

## Interview prep

**Q: Your agent retried a failed tool call. How did you decide what's safe
to retry and what isn't?**
A: I split tool failures into "retryable" and "fatal." Retryable means the
failure looks transient -- an exception, a timeout, or output that came
back malformed -- where a second attempt has a real chance of succeeding.
Fatal means the failure is deterministic, like a division by zero or the
planner asking for a tool that doesn't exist -- retrying that can never
change the outcome, so I route it straight to the error-rendering step
instead of wasting attempts. I tag the error string with a prefix
(`transient:`, `timeout:`, `invalid_output:`) at the point of failure and
have one function decide retryability from that prefix, so the retry logic
never has to re-derive "was this transient" from scratch.

**Q: How did you implement a timeout around a function call you don't
control?**
A: I ran the call in a worker thread via `ThreadPoolExecutor` and called
`future.result(timeout=...)`. If it doesn't finish in time, I raise my own
`ToolTimeoutError` and move on -- I don't wait for the slow call to
actually finish. The honest limitation is that Python can't forcibly kill
a thread, so the abandoned call keeps running in the background and its
result just gets thrown away. I wrote a test that proves that explicitly
rather than pretending the timeout actually stops the work.

**Q: What's the difference between "retrying" and "falling back" in your
design, and why does it matter?**
A: Retrying means trying the exact same tool call again, hoping the
failure was temporary. Falling back is what happens after retries are
exhausted -- instead of surfacing a raw internal error to the user, the
agent returns a pre-written, tool-specific degraded message. I made
fallback a separate graph node that goes straight to `END` instead of
through the normal render step, specifically so the two paths produce
different, testable output -- otherwise it's easy to accidentally collapse
"gave up" into the same generic error string regardless of which tool
failed or why.

**Q: Tell me about a bug you found by actually running your code instead
of just reading it.**
A: When I added the thread-based timeout wrapper, every call through the
RAG tool started failing with a SQLite thread-affinity error -- SQLite
connections are tied to the thread that created them by default, and my
timeout wrapper runs tool calls on a different thread. I could only have
found that by actually executing the code with the new timeout path; it
wasn't visible from reading either module in isolation. I fixed it at the
source -- `check_same_thread=False` plus a shared lock in the vector
store -- rather than special-casing around it in the agent code, and then
reran the entire repo's test suite (957 tests, 23 projects) to make sure
the fix didn't quietly break anything that depended on the old behavior.

**Q: Why validate a tool's output even when it reports success?**
A: Because "no exception, status looks fine" isn't the same thing as "the
data is actually usable." A dependency can return HTTP 200 with a
truncated or malformed body, especially under load or during a partial
outage. I added a per-tool schema check -- required fields present, right
types, not an accidental `NaN`/`inf` -- that runs only on results the tool
itself marked successful, and treat a failure there exactly like any other
retryable error. It's a small amount of code that catches a failure mode
pure exception-handling structurally can't see.

**Q: How did you test that your timeout was actually real and not just
"the code looks like it should time out"?**
A: I measured wall-clock time around the call. A tool configured to sleep
for 2 seconds, with a 0.05-second timeout, has to return control in well
under a second if the timeout is real -- if my implementation secretly
waited for the full sleep before reporting failure, that assertion would
catch it immediately. I did the same thing for the agent graph's own
timeout-exhausted-retries case, not just the low-level wrapper, since a
bug could just as easily be introduced at the integration point.

## Honesty notes (same discipline as every prior milestone)

- No hosted LLM or real network-bound tool is reachable from this account
  (unchanged since Milestone 3); `plan`-step routing is still the real,
  deterministic `MultiToolPlanner` from Milestone 32, reused unmodified.
- `langgraph` is still not installed/reachable; this project reuses
  Milestone 33's `langgraph_shim.py` unchanged rather than re-deriving it.
- The thread-pool timeout's "can't forcibly kill a thread" limitation is
  real and tested, not glossed over -- see `test_abandoned_worker_keeps_
  running_in_background` in `tests/test_timeout_wrapper.py`.
