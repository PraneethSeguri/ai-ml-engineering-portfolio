"""Milestone 41: a minimal, in-process emulation of the slice of AWS
Lambda's *invocation model* this project needs -- standing in for real
LocalStack's ``lambda`` service exactly the way
``projects/04-aws-s3-storage-workflow/src/s3_emulator.py`` stands in for S3
and ``projects/15-aws-sqs-ingestion-queue/src/sqs_emulator.py`` stands in
for SQS.

Deliberately **not** a full Lambda runtime (no container cold starts, no
real concurrency limits, no IAM, no real 15-minute timeout enforcement, no
layers/runtimes) -- only what a caller actually depends on when it treats
"a function" as the unit of event-driven compute:

- a function is registered once, under a stable name;
- invoking it hands the handler a JSON-shaped ``event`` plus a ``context``
  object carrying the same fields a real Lambda ``context`` carries that
  callers actually read (``function_name``, ``aws_request_id``,
  ``get_remaining_time_in_millis()``);
- a handler that raises is **not** silently swallowed -- the caller gets a
  real exception back (wrapped with the function name + request id, the
  same "don't lose the original traceback" discipline Milestone 15's
  ``SqsClientError`` chain uses), and the invocation is still counted as an
  error so observability (``LambdaFunction.error_count``) reflects what
  genuinely happened;
- successful and failed invocation counts are tracked per function, which
  is exactly the ground-truth counter ``event_source_mapping.py``'s tests
  use to prove retry/redrive behavior the same honest way Milestone 27's
  ``FlakyTool`` ground-truth counter proved tracing completeness.

A handler here has the exact real Lambda signature:
``handler(event: dict, context: LambdaContext) -> dict``.
"""
from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

HandlerFn = Callable[[dict, "LambdaContext"], dict]


@dataclass(frozen=True)
class LambdaContext:
    """Mirrors the handful of real ``LambdaContext`` fields/methods this
    project's handlers (and any future one) would actually read. Real AWS
    exposes many more (``invoked_function_arn``, ``log_group_name``, ...)
    -- left out because nothing here uses them, the same documented-scope
    discipline every emulator in this repo uses."""

    function_name: str
    aws_request_id: str
    _deadline_epoch_ms: float
    memory_limit_in_mb: int = 128

    def get_remaining_time_in_millis(self, *, now: float | None = None) -> int:
        now_ms = (time.time() if now is None else now) * 1000.0
        return max(0, int(self._deadline_epoch_ms - now_ms))


class LambdaError(Exception):
    """Base class for every error this module raises."""


class FunctionAlreadyRegisteredError(LambdaError, ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"a function named {name!r} is already registered")
        self.name = name


class FunctionNotFoundError(LambdaError, KeyError):
    def __init__(self, name: str) -> None:
        super().__init__(f"no function named {name!r} is registered")
        self.name = name


class LambdaInvocationError(LambdaError):
    """Raised by ``LambdaFunction.invoke``/``LambdaRuntime.invoke`` when the
    registered handler itself raises. Wraps (does not discard) the
    original exception, the same way a real Lambda invoke's response
    carries the original ``errorType``/``errorMessage`` instead of just a
    generic failure."""

    def __init__(self, function_name: str, request_id: str, original: BaseException) -> None:
        super().__init__(
            f"function {function_name!r} (request {request_id}) raised "
            f"{type(original).__name__}: {original}"
        )
        self.function_name = function_name
        self.request_id = request_id
        self.original = original


@dataclass
class LambdaFunction:
    """One registered function: its handler plus real, running invocation
    counters -- the ground truth ``event_source_mapping.py`` and this
    project's tests assert against directly, not inferred from side
    effects."""

    name: str
    handler: HandlerFn
    timeout_seconds: float = 30.0
    memory_limit_in_mb: int = 128
    invocation_count: int = field(default=0, init=False)
    success_count: int = field(default=0, init=False)
    error_count: int = field(default=0, init=False)

    def invoke(self, event: dict) -> dict:
        """Synchronous invocation (AWS calls this ``RequestResponse``
        invocation type -- the only type this emulator implements; real
        Lambda also offers fire-and-forget ``Event`` invocation, out of
        scope here because ``event_source_mapping.py`` needs the response
        to decide whether to delete the SQS message)."""
        request_id = str(uuid.uuid4())
        deadline_epoch_ms = (time.time() + self.timeout_seconds) * 1000.0
        context = LambdaContext(
            function_name=self.name,
            aws_request_id=request_id,
            _deadline_epoch_ms=deadline_epoch_ms,
            memory_limit_in_mb=self.memory_limit_in_mb,
        )
        self.invocation_count += 1
        try:
            result = self.handler(event, context)
        except Exception as exc:  # noqa: BLE001 -- deliberately broad: any
            # handler exception is a real invocation failure to report,
            # not a bug in this emulator.
            self.error_count += 1
            raise LambdaInvocationError(self.name, request_id, exc) from exc
        if not isinstance(result, dict):
            self.error_count += 1
            raise LambdaInvocationError(
                self.name,
                request_id,
                TypeError(f"handler must return a dict, got {type(result).__name__}"),
            )
        self.success_count += 1
        return result

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "invocation_count": self.invocation_count,
            "success_count": self.success_count,
            "error_count": self.error_count,
        }


class LambdaRuntime:
    """All registered functions in one emulated "account/region" -- what
    ``lambda_http_emulator.py`` wraps in HTTP, and what
    ``event_source_mapping.py`` invokes directly in-process."""

    def __init__(self) -> None:
        self._functions: dict[str, LambdaFunction] = {}

    def register(
        self,
        name: str,
        handler: HandlerFn,
        timeout_seconds: float = 30.0,
        memory_limit_in_mb: int = 128,
    ) -> LambdaFunction:
        if name in self._functions:
            raise FunctionAlreadyRegisteredError(name)
        fn = LambdaFunction(
            name=name,
            handler=handler,
            timeout_seconds=timeout_seconds,
            memory_limit_in_mb=memory_limit_in_mb,
        )
        self._functions[name] = fn
        return fn

    def get_function(self, name: str) -> LambdaFunction:
        fn = self._functions.get(name)
        if fn is None:
            raise FunctionNotFoundError(name)
        return fn

    def invoke(self, name: str, event: dict) -> dict:
        return self.get_function(name).invoke(event)

    def list_functions(self) -> list[str]:
        return sorted(self._functions)

    def delete_function(self, name: str) -> None:
        if name not in self._functions:
            raise FunctionNotFoundError(name)
        del self._functions[name]
