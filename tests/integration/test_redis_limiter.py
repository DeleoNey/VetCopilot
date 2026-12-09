import os
import uuid

import pytest
from redis.asyncio import Redis

from app.core.exceptions import RateLimitExceededError
from app.core.usage_limits import UsageLimiter

URL = os.environ.get("TEST_REDIS_URL")

pytestmark = pytest.mark.skipif(not URL, reason="TEST_REDIS_URL is not set")


@pytest.fixture
async def redis():
    client = Redis.from_url(URL)
    yield client
    await client.aclose()


async def test_rate_limit_and_quota_are_shared_between_limiter_instances(redis):
    vet_id = int(uuid.uuid4().int % 10**9)
    first = UsageLimiter(redis, rate_per_minute=2, daily_token_quota=100)
    second = UsageLimiter(redis, rate_per_minute=2, daily_token_quota=100)

    await first.check_rate(vet_id)
    await second.check_rate(vet_id)
    with pytest.raises(RateLimitExceededError):
        await first.check_rate(vet_id)

    await first.record_tokens(vet_id, 40)
    assert await second.tokens_used_today(vet_id) == 40
    await redis.delete(f"ai:rate:{vet_id}", first._tokens_key(vet_id))
