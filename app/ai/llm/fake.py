from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from app.ai.llm.base import LLMMessage, LLMResponse


@dataclass
class LLMCall:
    messages: list[LLMMessage]
    json_schema: dict[str, Any] | None
    temperature: float
    max_tokens: int | None


class FakeLLM:
    """Тестова «модель»: віддає заздалегідь підготовлені відповіді по черзі й запам'ятовує виклики."""

    def __init__(self, responses: Sequence[str | Exception], model: str = "fake-model") -> None:
        self._responses = list(responses)
        self.model = model
        self.calls: list[LLMCall] = []

    async def complete(
        self,
        messages: Sequence[LLMMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        self.calls.append(LLMCall(list(messages), json_schema, temperature, max_tokens))
        if not self._responses:
            raise AssertionError("FakeLLM: більше немає підготовлених відповідей")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResponse(
            text=item,
            model=self.model,
            prompt_tokens=sum(len(m.content) for m in messages) // 4 + 1,
            completion_tokens=len(item) // 4 + 1,
            latency_ms=1.0,
        )
