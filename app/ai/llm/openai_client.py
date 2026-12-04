import time
from collections.abc import Sequence
from typing import Any, Literal

import httpx
import openai
from openai import AsyncOpenAI

from app.ai.llm.base import LLMError, LLMMessage, LLMResponse


class OpenAICompatibleClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 60.0,
        max_retries: int = 2,
        structured_output: Literal["json_schema", "json_object"] = "json_schema",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self.structured_output = structured_output
        self._client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout,
            max_retries=max_retries,
            http_client=http_client,
        )

    async def complete(
        self,
        messages: Sequence[LLMMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if json_schema is not None:
            if self.structured_output == "json_schema":
                kwargs["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "response", "schema": json_schema},
                }
            else:
                kwargs["response_format"] = {"type": "json_object"}

        start = time.perf_counter()
        try:
            completion = await self._client.chat.completions.create(**kwargs)
        except openai.OpenAIError as exc:
            raise LLMError(f"LLM request failed: {type(exc).__name__}") from exc
        latency_ms = (time.perf_counter() - start) * 1000

        if not completion.choices or completion.choices[0].message.content is None:
            raise LLMError("LLM returned an empty response")
        usage = completion.usage
        return LLMResponse(
            text=completion.choices[0].message.content,
            model=completion.model or self.model,
            prompt_tokens=usage.prompt_tokens if usage else None,
            completion_tokens=usage.completion_tokens if usage else None,
            latency_ms=latency_ms,
        )
