"""Milestone 38: the core tracing primitives -- `TraceEvent` (one
structured, JSON-serializable record of one real agent step) and `Tracer`
(the append-only recorder every traced component below writes into).

**Design goal, stated plainly:** a real production agent observability
layer's whole job is to answer "what actually happened, in what order, with
what inputs and outputs, and how long did each step take" *without*
changing what the agent does. Every class in this project is therefore a
non-invasive wrapper -- it reads the exact same arguments/results the
unmodified agent underneath it already passes around, and records them,
but never alters control flow, retries, or the final reply. That's checked
directly in `tests/test_observable_agent.py`'s parity tests: a traced run
and an untraced run of the identical message produce byte-identical final
replies.

`Tracer.step()` is a context manager used like this::

    with tracer.step("tool_call", label="calculate", inputs={...}) as rec:
        result = do_the_real_work(...)
        rec.outputs = {...}
        rec.ok = result.ok
        rec.error = result.error

On a clean exit, a frozen `TraceEvent` is appended to `tracer.events` with
real start/end wall-clock timestamps and an elapsed duration. If the
wrapped code raises, the step is still recorded -- as `ok=False` with the
exception captured in `error` -- and the exception is re-raised unchanged,
so instrumenting a step never swallows a real failure or changes what the
caller downstream of it sees.
"""
from __future__ import annotations

import itertools
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


def _json_safe(value: Any) -> Any:
    """Best-effort recursive conversion of a value into something
    `json.dumps` can serialize, so a trace is always writable to a report
    file without the caller having to think about it. Objects with their
    own `to_dict()` (every `ToolResult`/`SubtaskResult`/etc. in this repo)
    are rendered via that method rather than `repr()`, so a trace's
    "outputs" field matches the real structured data, not a Python object
    address."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _json_safe(value.to_dict())
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_json_safe(v) for v in value]
    return repr(value)


@dataclass(frozen=True)
class TraceEvent:
    """One immutable, structured record of one real agent step."""

    seq: int
    step_type: str
    label: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    ok: bool | None
    error: str | None
    start_ts: float  # time.time() epoch seconds, wall clock, for display
    duration_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "step_type": self.step_type,
            "label": self.label,
            "inputs": _json_safe(self.inputs),
            "outputs": _json_safe(self.outputs),
            "ok": self.ok,
            "error": self.error,
            "start_iso": datetime.fromtimestamp(self.start_ts, tz=UTC).isoformat(),
            "duration_ms": round(self.duration_ms, 3),
        }


@dataclass
class _PendingStep:
    """The mutable object yielded by `Tracer.step()` -- the caller fills in
    `outputs`/`ok`/`error` as the real work completes, then `Tracer`
    freezes it into a `TraceEvent` on context-manager exit."""

    step_type: str
    label: str
    inputs: dict[str, Any]
    outputs: dict[str, Any] = field(default_factory=dict)
    ok: bool | None = None
    error: str | None = None


class Tracer:
    """Append-only recorder of `TraceEvent`s for one agent run (or one
    whole process, if reused -- nothing here is scoped to a single call).
    Thread-naive by design: this repo's agents run single-threaded except
    for Milestone 34's `timeout_wrapper` worker thread, and a tool call
    made on that worker thread still calls back into the *same* `Tracer`
    instance's `step()` synchronously from within that one call, so no
    concurrent-append race is actually exercised -- documented here rather
    than silently assumed safe for a heavier use this repo doesn't have."""

    def __init__(self) -> None:
        self.events: list[TraceEvent] = []
        self._seq = itertools.count(1)

    @contextmanager
    def step(self, step_type: str, label: str, inputs: dict[str, Any]) -> Iterator[_PendingStep]:
        pending = _PendingStep(step_type=step_type, label=label, inputs=dict(inputs))
        start = time.time()
        start_perf = time.perf_counter()
        try:
            yield pending
        except Exception as exc:  # noqa: BLE001 -- record, then re-raise unchanged.
            pending.ok = False
            pending.error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            duration_ms = (time.perf_counter() - start_perf) * 1000.0
            self.events.append(
                TraceEvent(
                    seq=next(self._seq),
                    step_type=pending.step_type,
                    label=pending.label,
                    inputs=pending.inputs,
                    outputs=pending.outputs,
                    ok=pending.ok,
                    error=pending.error,
                    start_ts=start,
                    duration_ms=duration_ms,
                )
            )

    def events_of(self, step_type: str) -> list[TraceEvent]:
        """All recorded events of one `step_type`, in recorded order --
        the main way a test or a caller asks "how many tool calls really
        happened?" rather than counting by hand."""
        return [e for e in self.events if e.step_type == step_type]

    def reset(self) -> None:
        """Clear all recorded events (sequence numbers keep counting up
        rather than restarting at 1, so a `seq` is unique across the whole
        `Tracer` instance's lifetime even across a `reset()` -- useful if a
        caller ever correlates an old log line by `seq`)."""
        self.events.clear()

    def to_dict(self) -> dict[str, Any]:
        return {"event_count": len(self.events), "events": [e.to_dict() for e in self.events]}

    def write_json(self, path: str) -> None:
        import json
        from pathlib import Path

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n")
