"""
Milestone 14 — Logging & observability basics for the Milestone 3 service.

Goal: structured (JSON) logs for every request the service handles, on both
the success path and the failure paths (validation errors, rate limiting,
model-not-loaded, oversized body, unhandled exceptions) — the kind of thing
a real deployment would ship to a log aggregator (CloudWatch Logs, GCP
Cloud Logging, an ELK/Loki stack, ...) rather than scrape from a terminal.

Design decisions (documented, not just implemented):

1. **One JSON object per line** (newline-delimited JSON, "NDJSON"), one log
   line per request, written through Python's standard ``logging`` module
   rather than hand-rolled ``print()``/file-write calls. This is the same
   shape real structured-logging libraries (``structlog``, ``python-json-
   logger``) produce, and it means every line is independently parseable by
   a log shipper without needing multi-line JSON parsing. ``structlog`` and
   ``python-json-logger`` were checked first and are **not installed** and
   not installable in this environment (same network-off constraint as
   every prior milestone's toolchain substitution) — confirmed below in
   PROGRESS.md. The standard-library ``logging`` module plus a small
   from-scratch ``JSONFormatter`` (this file) reproduces the actual
   externally-visible behavior (one structured JSON record per request) a
   real app using those libraries would produce; nothing about the
   service's behavior depends on which formatting library emits the JSON.

2. **A request ID per request** (``request_id``, a UUID4 generated in
   ``before_request`` and echoed back as the ``X-Request-ID`` response
   header). This is the single most useful observability primitive for a
   real service: it lets an operator correlate "the request a client says
   failed with X-Request-ID=<uuid>" to the exact log line for that request,
   across every log level it touched (an info line for the request, plus
   an error line for a failure during it), which a bare timestamp cannot
   reliably do under concurrent traffic.

3. **No raw feature values or predictions are ever logged.** The service
   handles 30 real (if public/benchmark) medical measurement features per
   request. Logging the literal request body would mean every request log
   line contains what, in a non-benchmark deployment, would be patient
   data — a real anti-pattern this project should not model even on a
   public dataset. Logs carry *metadata about the request* (method, path,
   status code, duration, client IP, request ID, model name, field-count/
   validation-error-count on a 422, retry-after on a 429) and deliberately
   never the feature vector, the predicted class, or the probabilities.
   This is documented explicitly (not an oversight) in the project README.

4. **Levels follow HTTP status, not request type**: 2xx/3xx -> INFO,
   4xx (client error: validation failure, rate limited, oversized body,
   bad JSON) -> WARNING (a client problem, not a service problem, but
   worth seeing in aggregate), 5xx (model not loaded, unhandled exception)
   -> ERROR. This lets a real log-aggregation dashboard alert on ERROR-rate
   without drowning in noise from ordinary 422s, while still keeping 4xx
   visible at WARNING for rate/abuse monitoring.

5. **Configurable output stream** (defaults to ``sys.stdout``, matching the
   container-logging convention from Milestone 4's Dockerfile — a
   container's stdout is what `docker logs` / a real log collector reads),
   but ``configure_logging(stream=...)`` accepts any writable stream so
   tests can point it at an ``io.StringIO()`` and assert on real emitted
   log lines instead of only on the public HTTP response.
"""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from typing import Any, TextIO

LOGGER_NAME = "service"

# Keys that are always present on a request-log record, in the order they
# should appear in the emitted JSON (cosmetic, but makes grepped output
# consistently readable).
_BASE_FIELDS = (
    "timestamp",
    "level",
    "event",
    "request_id",
    "method",
    "path",
    "status_code",
    "duration_ms",
    "client_ip",
)


class JSONFormatter(logging.Formatter):
    """Render a LogRecord as a single-line JSON object.

    Any extra fields attached to the record (via ``logger.info(msg,
    extra={...})``) are merged in after the base fields, so a record can
    carry event-specific context (e.g. ``model_name``, ``error_count``,
    ``retry_after_seconds``) without this formatter needing to know about
    every possible event type in advance.
    """

    #: standard attributes every LogRecord carries that are NOT meant to be
    #: re-emitted as "extra" fields (they're either already represented via
    #: _BASE_FIELDS/level/message, or are internal/unused here).
    _RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
        "message",
        "asctime",
    }

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S") + "Z",
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key in self._RESERVED:
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(
    stream: TextIO | None = None, *, level: int = logging.INFO
) -> logging.Logger:
    """Return the service's logger, configured with a single JSONFormatter
    handler writing to ``stream`` (default: real ``sys.stdout``).

    Calling this more than once (e.g. once per ``create_app()`` call, which
    tests do a lot) replaces the previous handler rather than stacking a
    new one on top each time — otherwise every repeated ``create_app()``
    call in a test session would duplicate every subsequent log line once
    per prior call, a real and easy-to-hit bug with naive
    ``logging.basicConfig()``-style setup.
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False  # don't also hand records to the root logger

    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JSONFormatter())
    logger.addHandler(handler)
    return logger


def new_request_id() -> str:
    return str(uuid.uuid4())


def monotonic_ms(start: float) -> float:
    """Elapsed milliseconds since ``start`` (a ``time.monotonic()`` value),
    rounded to 3 decimal places — monotonic, not wall-clock, so it's never
    skewed by an NTP adjustment mid-request."""
    return round((time.monotonic() - start) * 1000, 3)
