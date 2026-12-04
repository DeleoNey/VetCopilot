import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.security import redact_pii
from app.core.exceptions import JobNotFoundError, QueueUnavailableError
from app.models.ai_job import AIJob
from app.repositories.ai_job_repo import AIJobRepository
from app.worker.queue import JobQueue

logger = logging.getLogger(__name__)


class AIJobService:
    def __init__(self, session: AsyncSession, jobs: AIJobRepository, queue: JobQueue) -> None:
        self.session = session
        self.jobs = jobs
        self.queue = queue

    async def submit_intake(self, vet_id: int, text: str) -> AIJob:
        job = await self.jobs.add(vet_id=vet_id, kind="intake", input_text=redact_pii(text))
        await self.session.commit()
        try:
            await self.queue.enqueue_intake(job.id)
        except Exception as exc:
            logger.exception("enqueue failed", extra={"job_id": str(job.id)})
            await self.jobs.fail_queued(job.id, "queue unavailable")
            await self.session.commit()
            raise QueueUnavailableError() from exc
        return job

    async def get(self, vet_id: int, job_id: uuid.UUID) -> AIJob:
        job = await self.jobs.get_for_vet(job_id, vet_id)
        if job is None:
            raise JobNotFoundError()
        return job
