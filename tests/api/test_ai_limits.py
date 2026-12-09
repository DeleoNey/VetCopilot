import pytest

from app.ai.intake import IntakeService
from app.ai.llm.fake import FakeLLM
from app.api.dependencies import get_intake_service, get_job_queue, get_usage_limiter
from app.core.usage_limits import UsageLimiter
from app.main import app
from tests.fakes import fake_redis

GOOD = '{"symptoms": ["cough"], "duration_days": 3}'


@pytest.fixture
def limiter():
    instance = UsageLimiter(fake_redis(), rate_per_minute=2, daily_token_quota=10_000_000)
    app.dependency_overrides[get_usage_limiter] = lambda: instance
    return instance


@pytest.fixture
def intake_llm():
    service = IntakeService(FakeLLM([GOOD] * 20), cache_size=0)
    app.dependency_overrides[get_intake_service] = lambda: service


async def test_third_request_in_a_minute_gets_429_with_retry_after(client, limiter, intake_llm):
    for _ in range(2):
        assert (await client.post("/api/v1/ai/intake", json={"text": "cough"})).status_code == 200

    response = await client.post("/api/v1/ai/intake", json={"text": "cough"})

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0


async def test_limit_is_shared_by_all_ai_endpoints(client, limiter, intake_llm):
    class Queue:
        async def enqueue_intake(self, job_id):
            return None

    app.dependency_overrides[get_job_queue] = lambda: Queue()
    await client.post("/api/v1/ai/intake", json={"text": "cough"})
    await client.post("/api/v1/ai/intake/async", json={"text": "cough"})

    assert (await client.post("/api/v1/ai/search", json={"query": "cough"})).status_code == 429
    assert (await client.post("/api/v1/ai/triage", json={"text": "cough"})).status_code == 429


async def test_reading_a_job_is_not_rate_limited(client, limiter):
    for _ in range(5):
        response = await client.get("/api/v1/ai/jobs/00000000-0000-0000-0000-000000000000")
        assert response.status_code == 404


async def test_token_quota_blocks_further_ai_calls(client, intake_llm):
    instance = UsageLimiter(fake_redis(), rate_per_minute=100, daily_token_quota=1)
    app.dependency_overrides[get_usage_limiter] = lambda: instance

    first = await client.post("/api/v1/ai/intake", json={"text": "cough"})
    second = await client.post("/api/v1/ai/intake", json={"text": "cough"})

    assert first.status_code == 200
    assert second.status_code == 429
    assert "quota" in second.json()["detail"].lower()
    assert await instance.tokens_used_today(1) > 1


async def test_unauthenticated_requests_do_not_consume_the_limit(anon_client, limiter):
    for _ in range(5):
        assert (
            await anon_client.post("/api/v1/ai/intake", json={"text": "cough"})
        ).status_code == 401
    assert await limiter.redis.keys() == []
