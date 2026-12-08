import asyncio
import uuid
from typing import Any, Protocol


class CompletionNotifier(Protocol):
    async def triage_completed(self, triage_id: uuid.UUID, result: dict[str, Any]) -> None: ...


class CeleryCompletionNotifier:
    async def triage_completed(self, triage_id: uuid.UUID, result: dict[str, Any]) -> None:
        from app.webhooks.outbound import build_event
        from app.worker.tasks import deliver_triage_webhook

        event = build_event(triage_id, result)
        await asyncio.to_thread(deliver_triage_webhook.apply_async, args=[event])
