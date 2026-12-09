import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import UTC, datetime

from app.core.exceptions import RateLimitExceededError, TokenQuotaExceededError

WINDOW_SECONDS = 60


class UsageLimiter:
    def __init__(
        self,
        rate_per_minute: int,
        daily_token_quota: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.rate_per_minute = rate_per_minute
        self.daily_token_quota = daily_token_quota
        self._clock = clock
        self._calls: dict[int, deque[float]] = defaultdict(deque)
        self._tokens: dict[tuple[int, str], int] = defaultdict(int)

    def _today(self) -> str:
        return datetime.fromtimestamp(self._clock(), UTC).strftime("%Y-%m-%d")

    def check_rate(self, vet_id: int) -> None:
        now = self._clock()
        calls = self._calls[vet_id]
        while calls and calls[0] <= now - WINDOW_SECONDS:
            calls.popleft()
        if len(calls) >= self.rate_per_minute:
            retry_after = max(1, int(calls[0] + WINDOW_SECONDS - now) + 1)
            raise RateLimitExceededError(retry_after=retry_after)
        calls.append(now)

    def check_quota(self, vet_id: int) -> None:
        if self._tokens[(vet_id, self._today())] >= self.daily_token_quota:
            raise TokenQuotaExceededError(retry_after=self._seconds_until_midnight())

    def record_tokens(self, vet_id: int, tokens: int) -> None:
        self._tokens[(vet_id, self._today())] += max(0, tokens)
        today = self._today()
        for key in [k for k in self._tokens if k[1] != today]:
            del self._tokens[key]

    def tokens_used_today(self, vet_id: int) -> int:
        return self._tokens[(vet_id, self._today())]

    def _seconds_until_midnight(self) -> int:
        now = datetime.fromtimestamp(self._clock(), UTC)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return int(86400 - (now - midnight).total_seconds())
