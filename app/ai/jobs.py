import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.intake import IntakeService
from app.core.exceptions import IntakeExtractionError, LLMUnavailableError
from app.models.ai_job import JobStatus
from app.repositories.ai_job_repo import AIJobRepository

logger = logging.getLogger(__name__)


class RetryableJobError(Exception):
    pass


async def process_intake_job(
    job_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    intake: IntakeService,
    *,
    final_attempt: bool,
) -> str:
    async with session_factory() as session:
        repo = AIJobRepository(session)
        job = await repo.claim(job_id)
        await session.commit()
        if job is None:
            logger.info("job skipped", extra={"job_id": str(job_id)})
            return "skipped"
        text = job.input_text

        try:
            response = await intake.extract(text)
        except IntakeExtractionError as exc:
            await repo.finish(job_id, status=JobStatus.FAILED, error=str(exc))
            await session.commit()
            return JobStatus.FAILED
        except LLMUnavailableError as exc:
            if not final_attempt:
                raise RetryableJobError(str(exc)) from exc
            await repo.finish(job_id, status=JobStatus.FAILED, error=str(exc))
            await session.commit()
            return JobStatus.FAILED

        await repo.finish(
            job_id, status=JobStatus.SUCCEEDED, result=response.model_dump(mode="json")
        )
        await session.commit()
        return JobStatus.SUCCEEDED
