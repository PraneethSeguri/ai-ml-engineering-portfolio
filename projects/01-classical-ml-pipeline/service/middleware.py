"""
Milestone 12 — rate limiting & additional request-validation middleware for
the Milestone 3 model-serving API (``service/app.py``).

This API has no authentication (that's out of scope for Milestone 3/12), so
there's no "API key" or "user" to key a rate limit on. The only thing every
request genuinely has is a client address, so the limiter below keys on
``request.remote_addr`` — the standard approach for an auth-free public API
(the same thing an unauthenticated endpoint behind nginx/API-Gateway would
do with ``limit_req_zone $binary_remote_addr`` or a WAF rate-based rule).

Two independent concerns, kept in two small classes rather than one "do
everything" middleware function, so each is unit-testable on its own:

1. ``RateLimiter`` — a sliding-window request counter, per client key.
2. Request-size validation — handled via Flask's own
   ``MAX_CONTENT_LENGTH`` config (see ``app.py``), which this module
   documents and tests rather than reimplements, since Flask/Werkzeug
   already does this correctly and efficiently at the WSGI layer (it
   rejects an oversized body before it is even read into memory).
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Callable, Deque, Dict


class RateLimitExceededError(Exception):
    """Raised by ``RateLimiter.check`` when a key is over its budget."""

    def __init__(self, retry_after_seconds: float):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"rate limit exceeded; retry after {retry_after_seconds:.2f}s"
        )


@dataclass
class RateLimiter:
    """A sliding-window rate limiter, keyed per client.

    Deliberately a *sliding* window, not a *fixed* one. A fixed window
    (e.g. "reset the counter every :00 and :30 seconds") lets a client send
    ``max_requests`` right before a window boundary and another
    ``max_requests`` right after it — up to ~2x the intended rate in a
    short burst spanning the boundary. A sliding window instead remembers
    every individual request's timestamp per key and only counts the ones
    that fall within the trailing ``window_seconds``, so the limit holds
    over *any* ``window_seconds``-long interval, not just aligned ones.

    ``clock`` is injectable (defaults to ``time.monotonic``) specifically
    so tests can advance time deterministically with a fake clock instead
    of calling ``time.sleep`` and depending on real wall-clock timing.
    """

    max_requests: int
    window_seconds: float
    clock: Callable[[], float] = time.monotonic
    _requests: Dict[str, Deque[float]] = field(
        default_factory=lambda: defaultdict(deque), repr=False
    )

    def __post_init__(self) -> None:
        if self.max_requests <= 0:
            raise ValueError(f"max_requests must be > 0, got {self.max_requests!r}")
        if self.window_seconds <= 0:
            raise ValueError(
                f"window_seconds must be > 0, got {self.window_seconds!r}"
            )

    def _prune(self, key: str, now: float) -> Deque[float]:
        window = self._requests[key]
        cutoff = now - self.window_seconds
        while window and window[0] <= cutoff:
            window.popleft()
        return window

    def check(self, key: str) -> None:
        """Record one request for ``key``.

        Raises ``RateLimitExceededError`` (and does *not* record the
        request) if ``key`` is already at its budget within the trailing
        window; otherwise records the request's timestamp and returns.
        """
        now = self.clock()
        window = self._prune(key, now)
        if len(window) >= self.max_requests:
            oldest = window[0]
            retry_after = max(oldest + self.window_seconds - now, 0.0)
            raise RateLimitExceededError(retry_after)
        window.append(now)

    def remaining(self, key: str) -> int:
        """How many more requests ``key`` may make right now without
        exceeding the budget (does not itself count as a request)."""
        now = self.clock()
        window = self._prune(key, now)
        return max(self.max_requests - len(window), 0)

    def reset(self) -> None:
        """Clear all tracked request history for every key (test helper)."""
        self._requests.clear()
