import asyncio
import uuid
from typing import Protocol


class JobQueue(Protocol):
    async def enqueue_intake(self, job_id: uuid.UUID) -> None: ...


class CeleryJobQueue:
    async def enqueue_intake(self, job_id: uuid.UUID) -> None:
        from app.worker.tasks import run_intake_job

        await asyncio.to_thread(run_intake_job.apply_async, args=[str(job_id)])
