"""Milestone 34: real, wall-clock timeout enforcement around a tool call.

Milestone 33's `execute_tool_node` only classified a tool failure as
"transient" (retryable) when the tool call *raised an exception on its
own*. That is honest for a tool that fails fast, but it does nothing for a
tool that hangs -- calls a downstream dependency that never responds, or
is simply slow past the point the agent is willing to wait. A caller that
just calls `tool.call(...)` and waits has no way to notice that case at
all; it would block forever (or until whatever the tool's own, possibly
nonexistent, timeout is).

`call_with_timeout()` fixes that from the *caller's* side, the way a real
agent framework has to when it cannot assume every tool implements its own
timeout: it runs `tool.call(arguments)` in a worker thread and gives it
`timeout_seconds` to finish, via `concurrent.futures`. If the worker
hasn't finished in time, `call_with_timeout()` raises `ToolTimeoutError`
immediately -- the caller does not wait for the slow call to actually
finish.

Honest limitation (documented, not hidden): Python cannot forcibly kill a
running thread. If the tool call is still running when the timeout fires,
`call_with_timeout()` stops *waiting* for it, but the worker thread
continues running in the background until it finishes naturally (its
result is then simply discarded). This mirrors a well-known real-world
timeout limitation -- a cooperative in-process timeout can abandon slow
work but can't force-stop uncooperative code without a separate process or
OS-level mechanism (`subprocess` + `kill`, a worker pool, etc.), which is
out of scope for a free, local, single-process portfolio project. This is
tested directly in `tests/test_timeout_wrapper.py`
(`test_abandoned_worker_keeps_running_in_background`), not swept under the
rug.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any, Protocol


class ToolTimeoutError(RuntimeError):
    """Raised by `call_with_timeout` when a tool call does not finish
    within `timeout_seconds`."""


class _CallableTool(Protocol):
    def call(self, arguments: dict[str, Any]) -> Any: ...


# One shared, tiny thread pool rather than spinning up a new
# `ThreadPoolExecutor` per call -- a real agent serving many requests would
# want to reuse worker threads rather than pay OS thread-creation cost on
# every single tool invocation. `max_workers` is generous (8) relative to
# this portfolio's test concurrency, not tuned for production load.
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool-timeout")


def call_with_timeout(tool: _CallableTool, arguments: dict[str, Any], timeout_seconds: float) -> Any:
    """Call `tool.call(arguments)` with a real wall-clock deadline.

    Returns whatever `tool.call()` returns on success. Re-raises whatever
    exception `tool.call()` raised, unchanged, if it raised one within the
    time budget (so the caller's existing exception-classification logic
    is unaffected). Raises `ToolTimeoutError` if `tool.call()` had not
    finished by `timeout_seconds`.
    """
    if timeout_seconds <= 0:
        raise ValueError(f"timeout_seconds must be > 0, got {timeout_seconds}")
    future = _EXECUTOR.submit(tool.call, arguments)
    try:
        return future.result(timeout=timeout_seconds)
    except FutureTimeoutError as exc:
        raise ToolTimeoutError(
            f"tool call did not complete within {timeout_seconds}s timeout"
        ) from exc
