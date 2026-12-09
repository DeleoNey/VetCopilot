import json
import random
import time
import uuid
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import httpx

from app.core.webhook_signature import compute_signature
from app.webhooks.types import DeliveryAttempt

Outcome = Literal["delivered", "retry", "failed"]
EVENT_TYPE = "triage.completed"


class DeliveryLog(Protocol):
    async def record(self, attempt: DeliveryAttempt) -> None: ...

    async def for_triage(self, triage_id: str) -> list[DeliveryAttempt]: ...

    async def recent_failed(self, limit: int = 20) -> list[DeliveryAttempt]: ...


def build_event(triage_id: uuid.UUID, result: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": f"{EVENT_TYPE}:{triage_id}",
        "type": EVENT_TYPE,
        "triage_id": str(triage_id),
        "level": result["level"],
        "confidence": result["confidence"],
        "needs_human_review": result["needs_human_review"],
        "reviewed": result["reviewed"],
    }


def backoff_seconds(attempt: int, *, base: int = 5, cap: int = 300, jitter: bool = True) -> float:
    delay = min(base * 2 ** (attempt - 1), cap)
    return random.uniform(delay / 2, delay) if jitter else float(delay)


def classify(status_code: int) -> Outcome:
    if 200 <= status_code < 300:
        return "delivered"
    if status_code == 429 or status_code >= 500:
        return "retry"
    return "failed"


async def deliver_once(
    client: httpx.AsyncClient,
    log: DeliveryLog,
    *,
    url: str,
    secret: str,
    event: dict[str, Any],
    attempt: int,
    max_attempts: int,
) -> Outcome:
    body = json.dumps(event, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Timestamp": timestamp,
        "X-Signature": compute_signature(secret, timestamp, body),
        "X-Event-Id": event["event_id"],
    }
    http_status: int | None = None
    error: str | None = None
    try:
        response = await client.post(url, content=body, headers=headers)
        http_status = response.status_code
        outcome = classify(http_status)
        if outcome != "delivered":
            error = f"HTTP {http_status}"
    except httpx.HTTPError as exc:
        outcome = "retry"
        error = type(exc).__name__

    if outcome == "retry" and attempt >= max_attempts:
        outcome = "failed"
    status = {"delivered": "delivered", "retry": "retrying", "failed": "failed"}[outcome]
    await log.record(
        DeliveryAttempt(
            triage_id=event["triage_id"],
            attempt=attempt,
            status=status,
            http_status=http_status,
            error=error,
            attempted_at=datetime.now(UTC).isoformat(),
        )
    )
    return outcome
