# Фаза 0: FakeLLM — «модель» для тестів без мережі й без грошей
import pytest

from app.ai.llm.base import LLMError, LLMMessage
from app.ai.llm.fake import FakeLLM


async def test_returns_scripted_responses_in_order():
    fake = FakeLLM(["first", "second"])

    first = await fake.complete([LLMMessage("user", "hi")])
    second = await fake.complete([LLMMessage("user", "hi again")])

    assert [first.text, second.text] == ["first", "second"]


async def test_records_every_call():
    fake = FakeLLM(["ok"])
    schema = {"type": "object"}

    await fake.complete(
        [LLMMessage("system", "rules"), LLMMessage("user", "hello")],
        json_schema=schema,
        temperature=0.3,
        max_tokens=50,
    )

    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert [(m.role, m.content) for m in call.messages] == [("system", "rules"), ("user", "hello")]
    assert call.json_schema == schema
    assert call.temperature == 0.3
    assert call.max_tokens == 50


async def test_scripted_exception_is_raised():
    fake = FakeLLM([LLMError("boom")])
    with pytest.raises(LLMError, match="boom"):
        await fake.complete([LLMMessage("user", "hi")])


async def test_fails_loudly_when_script_is_exhausted():
    fake = FakeLLM([])
    with pytest.raises(AssertionError):
        await fake.complete([LLMMessage("user", "hi")])


async def test_reports_model_and_token_usage():
    fake = FakeLLM(["some answer"], model="my-model")

    reply = await fake.complete([LLMMessage("user", "a question")])

    assert reply.model == "my-model"
    assert reply.prompt_tokens > 0
    assert reply.completion_tokens > 0
    assert reply.latency_ms >= 0
