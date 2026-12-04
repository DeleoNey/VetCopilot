import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_job import AIJob, JobStatus


class AIJobRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, *, vet_id: int, kind: str, input_text: str) -> AIJob:
        job = AIJob(vet_id=vet_id, kind=kind, input_text=input_text)
        self.session.add(job)
        await self.session.flush()
        return job

    async def get(self, job_id: uuid.UUID) -> AIJob | None:
        return await self.session.get(AIJob, job_id)

    async def get_for_vet(self, job_id: uuid.UUID, vet_id: int) -> AIJob | None:
        stmt = select(AIJob).where(AIJob.id == job_id, AIJob.vet_id == vet_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def claim(self, job_id: uuid.UUID) -> AIJob | None:
        """Атомарно: queued|running -> running, attempts + 1.

        None означає «нічого робити»: завдання вже завершене (повторна доставка після успіху)
        або його не існує. Стан running дозволений навмисно: так завдання підхоплюється
        після падіння воркера (acks_late повертає повідомлення в чергу).
        """
        stmt = (
            update(AIJob)
            .where(AIJob.id == job_id, AIJob.status.in_((JobStatus.QUEUED, JobStatus.RUNNING)))
            .values(
                status=JobStatus.RUNNING,
                attempts=AIJob.attempts + 1,
                started_at=datetime.now(UTC),
            )
        )
        result = await self.session.execute(stmt)
        if result.rowcount == 0:
            return None
        # bulk UPDATE обходить identity map, тому перечитуємо рядок примусово
        return await self.session.get(AIJob, job_id, populate_existing=True)

    async def finish(
        self,
        job_id: uuid.UUID,
        *,
        status: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> bool:
        """running -> succeeded|failed. False, якщо завдання вже було завершене (ідемпотентність)."""
        stmt = (
            update(AIJob)
            .where(AIJob.id == job_id, AIJob.status == JobStatus.RUNNING)
            .values(status=status, result=result, error=error, finished_at=datetime.now(UTC))
        )
        return (await self.session.execute(stmt)).rowcount == 1
