import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.logging_setup import request_id_var

logger = logging.getLogger(__name__)

SOURCE = "vetcopilot"
VISIT_CREATED = "visit.created"
TRIAGE_COMPLETED = "triage.completed"


@dataclass(frozen=True)
class PublishedEvent:
    type: str
    detail: dict[str, Any]


class EventPublisher(Protocol):
    async def publish(self, event_type: str, detail: dict[str, Any]) -> None: ...


class InMemoryEventPublisher:
    def __init__(self) -> None:
        self.events: list[PublishedEvent] = []

    async def publish(self, event_type: str, detail: dict[str, Any]) -> None:
        self.events.append(
            PublishedEvent(event_type, {**detail, "request_id": request_id_var.get()})
        )


class NoOpEventPublisher:
    async def publish(self, event_type: str, detail: dict[str, Any]) -> None:
        return None


class EventBridgePublisher:
    def __init__(self, client: Any, bus_name: str) -> None:
        self.client = client
        self.bus_name = bus_name

    async def publish(self, event_type: str, detail: dict[str, Any]) -> None:
        entry = {
            "EventBusName": self.bus_name,
            "Source": SOURCE,
            "DetailType": event_type,
            "Detail": json.dumps({**detail, "request_id": request_id_var.get()}),
        }
        response = await asyncio.to_thread(self.client.put_events, Entries=[entry])
        if response.get("FailedEntryCount"):
            error = response["Entries"][0].get("ErrorCode", "unknown")
            raise RuntimeError(f"EventBridge rejected the event: {error}")


async def publish_safely(
    publisher: EventPublisher, event_type: str, detail: dict[str, Any]
) -> None:
    try:
        await publisher.publish(event_type, detail)
    except Exception:
        logger.exception("event publish failed", extra={"event_type": event_type})


def visit_created_detail(visit_id: int, pet_id: int, vet_id: int) -> dict[str, Any]:
    return {"visit_id": visit_id, "pet_id": pet_id, "vet_id": vet_id}


def triage_completed_detail(triage_id: str, vet_id: int, result: dict[str, Any]) -> dict[str, Any]:
    return {
        "triage_id": triage_id,
        "vet_id": vet_id,
        "level": result["level"],
        "confidence": result["confidence"],
        "needs_human_review": result["needs_human_review"],
        "reviewed": result["reviewed"],
    }
