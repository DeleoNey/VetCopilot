import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from redis.asyncio import Redis

from app.core.exceptions import RateLimitExceededError, TokenQuotaExceededError

WINDOW_SECONDS = 60
QUOTA_KEY_TTL_SECONDS = 2 * 86400


class UsageLimiter:
    def __init__(
        self,
        redis: Redis,
        rate_per_minute: int,
        daily_token_quota: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.redis = redis
        self.rate_per_minute = rate_per_minute
        self.daily_token_quota = daily_token_quota
        self._clock = clock

    def _today(self) -> str:
        return datetime.fromtimestamp(self._clock(), UTC).strftime("%Y-%m-%d")

    def _rate_key(self, vet_id: int) -> str:
        return f"ai:rate:{vet_id}"

    def _tokens_key(self, vet_id: int) -> str:
        return f"ai:tokens:{vet_id}:{self._today()}"

    async def check_rate(self, vet_id: int) -> None:
        now = self._clock()
        key = self._rate_key(vet_id)
        member = f"{now}:{uuid.uuid4().hex}"
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.zremrangebyscore(key, 0, now - WINDOW_SECONDS)
            pipe.zadd(key, {member: now})
            pipe.zcard(key)
            pipe.zrange(key, 0, 0, withscores=True)
            pipe.expire(key, WINDOW_SECONDS * 2)
            _, _, count, oldest, _ = await pipe.execute()
        if count > self.rate_per_minute:
            await self.redis.zrem(key, member)
            retry_after = max(1, int(oldest[0][1] + WINDOW_SECONDS - now) + 1)
            raise RateLimitExceededError(retry_after=retry_after)

    async def check_quota(self, vet_id: int) -> None:
        if await self.tokens_used_today(vet_id) >= self.daily_token_quota:
            raise TokenQuotaExceededError(retry_after=self._seconds_until_midnight())

    async def record_tokens(self, vet_id: int, tokens: int) -> None:
        key = self._tokens_key(vet_id)
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incrby(key, max(0, tokens))
            pipe.expire(key, QUOTA_KEY_TTL_SECONDS)
            await pipe.execute()

    async def tokens_used_today(self, vet_id: int) -> int:
        return int(await self.redis.get(self._tokens_key(vet_id)) or 0)

    def _seconds_until_midnight(self) -> int:
        now = datetime.fromtimestamp(self._clock(), UTC)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return int(86400 - (now - midnight).total_seconds())
