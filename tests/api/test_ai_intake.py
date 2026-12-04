# Фаза 1: POST /api/v1/ai/intake (FakeLLM підставлено через dependency_overrides)
import json
import logging

import pytest
from app.ai.intake import IntakeService
from app.ai.llm.base import LLMError
from app.ai.llm.fake import FakeLLM

from app.api.dependencies import get_intake_service
from app.main import app

URL = "/api/v1/ai/intake"
TEXT = "Rex has been coughing for 3 days"


def good(**overrides) -> str:
    data = {
        "pet_name": "Rex",
        "species": "dog",
        "symptoms": ["Cough"],
        "duration_days": 3,
        "severity_hint": "mild",
        "red_flags": [],
    }
    return json.dumps(data | overrides)


@pytest.fixture
def use_llm(override_db):
    def install(fake: FakeLLM) -> FakeLLM:
        service = IntakeService(fake)  # один екземпляр на тест, як lru_cache у продакшені: працює кеш
        app.dependency_overrides[get_intake_service] = lambda: service
        return fake

    return install


async def test_intake_returns_draft_and_meta(client, use_llm):
    use_llm(FakeLLM([good()], model="tiny-model"))

    response = await client.post(URL, json={"text": TEXT})

    assert response.status_code == 200
    body = response.json()
    assert body["draft"] == {
        "pet_name": "Rex",
        "species": "dog",
        "symptoms": ["cough"],
        "duration_days": 3,
        "severity_hint": "mild",
        "red_flags": [],
    }
    assert body["meta"]["model"] == "tiny-model"
    assert body["meta"]["prompt_version"] == "intake_v1"
    assert body["meta"]["attempts"] == 1
    assert body["meta"]["cached"] is False


async def test_intake_requires_authentication(anon_client, use_llm):
    fake = use_llm(FakeLLM([good()]))

    response = await anon_client.post(URL, json={"text": TEXT})

    assert response.status_code == 401
    assert fake.calls == []  # до моделі навіть не дійшли


@pytest.mark.parametrize(
    "payload",
    [{"text": ""}, {"text": "   "}, {"text": "x" * 4001}, {}, {"text": TEXT, "model": "gpt"}],
    ids=["empty", "blank", "too-long", "missing", "extra-field"],
)
async def test_intake_rejects_invalid_input(client, use_llm, payload):
    fake = use_llm(FakeLLM([good()]))

    response = await client.post(URL, json=payload)

    assert response.status_code == 422
    assert fake.calls == []


async def test_intake_returns_422_when_model_keeps_returning_garbage(client, use_llm):
    fake = use_llm(FakeLLM(["not json", "still not json"]))

    response = await client.post(URL, json={"text": TEXT})

    assert response.status_code == 422
    assert response.json() == {"detail": "Could not extract valid data from the text"}
    assert len(fake.calls) == 2


async def test_intake_returns_503_when_llm_is_down(client, use_llm):
    use_llm(FakeLLM([LLMError("connection refused")]))

    response = await client.post(URL, json={"text": TEXT})

    assert response.status_code == 503
    assert response.json() == {"detail": "LLM service unavailable"}


async def test_repeated_request_is_served_from_cache(client, use_llm):
    fake = use_llm(FakeLLM([good()]))

    first = await client.post(URL, json={"text": TEXT})
    second = await client.post(URL, json={"text": TEXT})

    assert len(fake.calls) == 1
    assert first.json()["meta"]["cached"] is False
    assert second.json()["meta"]["cached"] is True


async def test_service_log_carries_the_request_id(client, use_llm, caplog):
    caplog.set_level(logging.INFO)
    use_llm(FakeLLM([good()]))

    response = await client.post(URL, json={"text": TEXT}, headers={"X-Request-ID": "intake-req-1"})

    assert response.headers["X-Request-ID"] == "intake-req-1"
    records = [r for r in caplog.records if r.name == "app.ai.intake"]
    assert len(records) == 1
    assert records[0].request_id == "intake-req-1"
