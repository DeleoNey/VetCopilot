import hashlib
import logging
from collections import OrderedDict

from pydantic import ValidationError

from app.ai.json_utils import extract_json
from app.ai.llm.base import LLMClient, LLMError, LLMMessage
from app.ai.prompts import load_prompt
from app.ai.security import redact_pii
from app.core.exceptions import IntakeExtractionError, LLMUnavailableError
from app.schemas.ai import IntakeMeta, IntakeResponse, VisitDraft

logger = logging.getLogger(__name__)

PROMPT_VERSION = "intake_v1"


class IntakeService:
    def __init__(
        self,
        llm: LLMClient,
        *,
        prompt_version: str = PROMPT_VERSION,
        max_attempts: int = 2,
        cache_size: int = 128,
    ) -> None:
        self.llm = llm
        self.prompt_version = prompt_version
        self.max_attempts = max_attempts
        self._system_prompt = load_prompt(prompt_version)
        self._cache: OrderedDict[str, IntakeResponse] = (
            OrderedDict()
        )
        self._cache_size = cache_size

    async def extract(self, text: str) -> IntakeResponse:
        safe_text = redact_pii(text)
        key = hashlib.sha256(f"{self.prompt_version}\n{safe_text}".encode()).hexdigest()
        if key in self._cache:
            self._cache.move_to_end(key)
            hit = self._cache[key]
            return hit.model_copy(
                update={"meta": hit.meta.model_copy(update={"cached": True, "latency_ms": 0.0})}
            )

        messages = [
            LLMMessage("system", self._system_prompt),
            LLMMessage("user", safe_text),
        ]
        schema = VisitDraft.model_json_schema()
        prompt_tokens = completion_tokens = 0
        latency_ms = 0.0

        for attempt in range(1, self.max_attempts + 1):
            try:
                reply = await self.llm.complete(messages, json_schema=schema, temperature=0.0)
            except LLMError as exc:
                raise LLMUnavailableError() from exc
            prompt_tokens += reply.prompt_tokens or 0
            completion_tokens += reply.completion_tokens or 0
            latency_ms += reply.latency_ms

            try:
                draft = VisitDraft.model_validate(extract_json(reply.text))
            except (ValueError, ValidationError) as exc:
                messages = [
                    *messages,
                    LLMMessage("assistant", reply.text),
                    LLMMessage(
                        "user",
                        f"Your previous answer was invalid: {str(exc)[:500]}\n"
                        "Return ONLY a corrected JSON object.",
                    ),
                ]
                continue

            result = IntakeResponse(
                draft=draft,
                meta=IntakeMeta(
                    model=reply.model,
                    prompt_version=self.prompt_version,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=round(latency_ms, 2),
                    attempts=attempt,
                    cached=False,
                ),
            )
            self._remember(key, result)
            logger.info(
                "intake extracted",
                extra={
                    "model": reply.model,
                    "prompt_version": self.prompt_version,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "attempts": attempt,
                },
            )
            return result

        logger.warning("intake extraction failed", extra={"attempts": self.max_attempts})
        raise IntakeExtractionError()

    def _remember(self, key: str, result: IntakeResponse) -> None:
        self._cache[key] = result
        if len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)
