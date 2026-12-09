"""
Milestone 12 — unit tests for service/middleware.py's RateLimiter.

All tests use a fake, manually-advanced clock instead of time.sleep(), so
the whole suite runs in well under a second and the sliding-window
behavior is verified deterministically rather than depending on real
wall-clock timing (which would make the tests flaky under CI load).
"""
from __future__ import annotations

import pytest

from service.middleware import RateLimiter, RateLimitExceededError


class FakeClock:
    """A controllable clock: starts at 0.0, advances only when told to."""

    def __init__(self) -> None:
        self._now = 0.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


@pytest.fixture()
def clock() -> FakeClock:
    return FakeClock()


def test_requests_within_budget_all_succeed(clock):
    limiter = RateLimiter(max_requests=3, window_seconds=10.0, clock=clock)
    for _ in range(3):
        limiter.check("client-a")  # must not raise


def test_the_request_over_budget_raises(clock):
    limiter = RateLimiter(max_requests=3, window_seconds=10.0, clock=clock)
    for _ in range(3):
        limiter.check("client-a")

    with pytest.raises(RateLimitExceededError):
        limiter.check("client-a")


def test_rejected_request_is_not_itself_counted(clock):
    """A request that gets rejected shouldn't consume budget — otherwise a
    client already over the limit could never recover once the window
    slides, because the rejected attempts would keep re-filling it."""
    limiter = RateLimiter(max_requests=1, window_seconds=10.0, clock=clock)
    limiter.check("client-a")

    for _ in range(5):
        with pytest.raises(RateLimitExceededError):
            limiter.check("client-a")

    # Only the one real accepted request should still be in the window.
    assert limiter.remaining("client-a") == 0
    clock.advance(10.01)
    assert limiter.remaining("client-a") == 1


def test_window_slides_and_old_requests_expire(clock):
    limiter = RateLimiter(max_requests=2, window_seconds=5.0, clock=clock)
    limiter.check("client-a")
    clock.advance(3.0)
    limiter.check("client-a")

    # Both requests (at t=0 and t=3) are still within the last 5s at t=3.
    with pytest.raises(RateLimitExceededError):
        limiter.check("client-a")

    # Advance past the first request's expiry (it ages out at t=5), but not
    # the second's (ages out at t=8): exactly one slot should free up.
    clock.advance(2.01)  # now t=5.01
    limiter.check("client-a")  # succeeds: the t=0 request has expired

    with pytest.raises(RateLimitExceededError):
        limiter.check("client-a")  # t=3 and t=5.01 requests both still live


def test_retry_after_reflects_when_the_oldest_request_expires(clock):
    limiter = RateLimiter(max_requests=1, window_seconds=10.0, clock=clock)
    limiter.check("client-a")
    clock.advance(4.0)

    with pytest.raises(RateLimitExceededError) as exc_info:
        limiter.check("client-a")

    # The one request was made at t=0 and expires at t=10; we're at t=4,
    # so the client should be told to retry in 6 seconds.
    assert exc_info.value.retry_after_seconds == pytest.approx(6.0)


def test_different_clients_have_independent_budgets(clock):
    limiter = RateLimiter(max_requests=1, window_seconds=10.0, clock=clock)
    limiter.check("client-a")

    with pytest.raises(RateLimitExceededError):
        limiter.check("client-a")

    limiter.check("client-b")  # a different key must not be affected


def test_remaining_reports_correctly_without_consuming_budget(clock):
    limiter = RateLimiter(max_requests=2, window_seconds=10.0, clock=clock)
    assert limiter.remaining("client-a") == 2

    limiter.check("client-a")
    assert limiter.remaining("client-a") == 1
    # Calling remaining() again must not itself count as a request.
    assert limiter.remaining("client-a") == 1

    limiter.check("client-a")
    assert limiter.remaining("client-a") == 0


def test_reset_clears_all_tracked_clients(clock):
    limiter = RateLimiter(max_requests=1, window_seconds=10.0, clock=clock)
    limiter.check("client-a")
    limiter.check("client-b")

    limiter.reset()

    assert limiter.remaining("client-a") == 1
    assert limiter.remaining("client-b") == 1


@pytest.mark.parametrize("bad_max_requests", [0, -1, -100])
def test_non_positive_max_requests_is_rejected(bad_max_requests):
    with pytest.raises(ValueError):
        RateLimiter(max_requests=bad_max_requests, window_seconds=10.0)


@pytest.mark.parametrize("bad_window", [0, -1.0, -0.001])
def test_non_positive_window_seconds_is_rejected(bad_window):
    with pytest.raises(ValueError):
        RateLimiter(max_requests=5, window_seconds=bad_window)
