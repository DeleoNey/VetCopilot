import pytest

from app.core.exceptions import RateLimitExceededError, TokenQuotaExceededError
from app.core.usage_limits import UsageLimiter


class Clock:
    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def make(rate=3, quota=100, clock=None) -> UsageLimiter:
    return UsageLimiter(rate, quota, clock or Clock())


def test_requests_within_the_limit_pass():
    limiter = make(rate=3)
    for _ in range(3):
        limiter.check_rate(1)


def test_request_over_the_limit_is_rejected_with_retry_after():
    clock = Clock()
    limiter = make(rate=2, clock=clock)
    limiter.check_rate(1)
    clock.now += 10
    limiter.check_rate(1)

    with pytest.raises(RateLimitExceededError) as error:
        limiter.check_rate(1)

    assert 50 <= error.value.retry_after <= 52


def test_window_slides_so_old_calls_stop_counting():
    clock = Clock()
    limiter = make(rate=1, clock=clock)
    limiter.check_rate(1)
    clock.now += 61
    limiter.check_rate(1)


def test_limits_are_per_vet():
    limiter = make(rate=1)
    limiter.check_rate(1)
    limiter.check_rate(2)
    with pytest.raises(RateLimitExceededError):
        limiter.check_rate(1)


def test_rejected_calls_do_not_extend_the_window():
    clock = Clock()
    limiter = make(rate=1, clock=clock)
    limiter.check_rate(1)
    for _ in range(5):
        clock.now += 5
        with pytest.raises(RateLimitExceededError):
            limiter.check_rate(1)
    clock.now += 40
    limiter.check_rate(1)


def test_quota_blocks_after_tokens_are_used_up():
    limiter = make(quota=100)
    limiter.check_quota(1)
    limiter.record_tokens(1, 100)
    with pytest.raises(TokenQuotaExceededError):
        limiter.check_quota(1)


def test_quota_is_per_vet_and_resets_next_day():
    clock = Clock(1_800_000_000.0)
    limiter = make(quota=10, clock=clock)
    limiter.record_tokens(1, 10)
    limiter.check_quota(2)
    clock.now += 86400
    limiter.check_quota(1)
    assert limiter.tokens_used_today(1) == 0


def test_quota_retry_after_points_to_next_midnight():
    limiter = make(quota=1)
    limiter.record_tokens(1, 1)
    with pytest.raises(TokenQuotaExceededError) as error:
        limiter.check_quota(1)
    assert 0 < error.value.retry_after <= 86400


def test_negative_token_counts_are_ignored():
    limiter = make(quota=10)
    limiter.record_tokens(1, -500)
    assert limiter.tokens_used_today(1) == 0
