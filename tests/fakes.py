import time
import uuid
from typing import Any

from fakeredis import FakeAsyncRedis

from app.core.logging_setup import request_id_var
from app.events.publisher import PublishedEvent
from app.webhooks.outbound import DeliveryAttempt


class InMemoryEventPublisher:
    def __init__(self) -> None:
        self.events: list[PublishedEvent] = []

    async def publish(self, event_type: str, detail: dict[str, Any]) -> None:
        self.events.append(
            PublishedEvent(event_type, {**detail, "request_id": request_id_var.get()})
        )


class InMemoryEventStore:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}

    async def claim(self, event_id: str, *, ttl_seconds: int) -> bool:
        now = int(time.time())
        existing = self.items.get(event_id)
        if existing and existing["expires_at"] >= now:
            return False
        self.items[event_id] = {
            "event_id": event_id,
            "status": "received",
            "received_at": now,
            "expires_at": now + ttl_seconds,
        }
        return True

    async def attach_job(self, event_id: str, job_id: uuid.UUID) -> None:
        self.items[event_id].update(status="processed", job_id=str(job_id))

    async def release(self, event_id: str) -> None:
        self.items.pop(event_id, None)

    async def get(self, event_id: str) -> dict[str, Any] | None:
        return self.items.get(event_id)


class InMemoryDeliveryLog:
    def __init__(self) -> None:
        self.items: list[DeliveryAttempt] = []

    async def record(self, attempt: DeliveryAttempt) -> None:
        self.items.append(attempt)

    async def for_triage(self, triage_id: str) -> list[DeliveryAttempt]:
        return sorted((a for a in self.items if a.triage_id == triage_id), key=lambda a: a.attempt)

    async def recent_failed(self, limit: int = 20) -> list[DeliveryAttempt]:
        failed = [a for a in self.items if a.status == "failed"]
        return sorted(failed, key=lambda a: a.attempted_at, reverse=True)[:limit]


def fake_redis() -> FakeAsyncRedis:
    return FakeAsyncRedis()
