import json
import logging

from pydantic import ValidationError

from app.core.config import settings
from app.core.exceptions import (
    InvalidPayloadError,
    UnknownVetError,
    WebhookNotConfiguredError,
)
from app.core.webhook_signature import verify_signature
from app.repositories.user_repo import UserRepository
from app.schemas.ai import WebhookAccepted, WebhookMessage
from app.services.ai_job_service import AIJobService
from app.webhooks.store import EventStore

logger = logging.getLogger(__name__)


def secret_is_configured(secret: str) -> bool:
    return bool(secret) and not secret.startswith("change-me")


class WebhookService:
    def __init__(
        self,
        secret: str,
        events: EventStore,
        jobs: AIJobService,
        users: UserRepository,
        *,
        ttl_seconds: int | None = None,
    ) -> None:
        self.secret = secret
        self.events = events
        self.jobs = jobs
        self.users = users
        self.ttl_seconds = ttl_seconds or settings.webhook_event_ttl_seconds

    async def receive_message(
        self, body: bytes, timestamp: str | None, signature: str | None
    ) -> WebhookAccepted:
        if not secret_is_configured(self.secret):
            raise WebhookNotConfiguredError()
        verify_signature(self.secret, timestamp, signature, body)
        try:
            message = WebhookMessage.model_validate(json.loads(body))
        except (ValueError, ValidationError) as exc:
            raise InvalidPayloadError() from exc
        vet = await self.users.get_by_id(message.vet_id)
        if vet is None or not vet.is_active:
            raise UnknownVetError()

        if not await self.events.claim(message.event_id, ttl_seconds=self.ttl_seconds):
            logger.info("duplicate webhook ignored", extra={"event_id": message.event_id})
            return WebhookAccepted(event_id=message.event_id, job_id=None, duplicate=True)

        try:
            job = await self.jobs.submit_intake(message.vet_id, message.text)
        except Exception:
            await self.events.release(message.event_id)
            raise
        await self.events.attach_job(message.event_id, job.id)
        return WebhookAccepted(event_id=message.event_id, job_id=job.id, duplicate=False)
