import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.ai.llm.base import LLMClient, LLMMessage, LLMResponse


class CassetteMiss(Exception):
    pass


def request_key(
    model: str,
    messages: Sequence[LLMMessage],
    json_schema: dict[str, Any] | None,
    temperature: float,
    max_tokens: int | None,
) -> str:
    payload = {
        "model": model,
        "messages": [[m.role, m.content] for m in messages],
        "schema": json_schema,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


class CassetteLLM:
    def __init__(self, path: Path, model: str, inner: LLMClient | None = None) -> None:
        self.path = path
        self.model = model
        self.inner = inner
        self.hits = 0
        self.recorded = 0
        self._entries: dict[str, dict[str, Any]] = {}
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if line:
                    entry = json.loads(line)
                    self._entries[entry["key"]] = entry

    async def complete(
        self,
        messages: Sequence[LLMMessage],
        *,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        key = request_key(self.model, messages, json_schema, temperature, max_tokens)
        entry = self._entries.get(key)
        if entry is None:
            if self.inner is None:
                raise CassetteMiss(
                    f"No recorded response in {self.path.name} for this request. "
                    "The prompt, schema or pipeline changed: re-record with "
                    "`uv run python -m evals.ci --record`."
                )
            reply = await self.inner.complete(
                messages, json_schema=json_schema, temperature=temperature, max_tokens=max_tokens
            )
            entry = {
                "key": key,
                "text": reply.text,
                "prompt_tokens": reply.prompt_tokens,
                "completion_tokens": reply.completion_tokens,
            }
            self._entries[key] = entry
            self.recorded += 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        else:
            self.hits += 1
        return LLMResponse(
            text=entry["text"],
            model=self.model,
            prompt_tokens=entry["prompt_tokens"],
            completion_tokens=entry["completion_tokens"],
            latency_ms=0.0,
        )
