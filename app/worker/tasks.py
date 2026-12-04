import asyncio
import uuid

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ai.jobs import RetryableJobError, process_intake_job
from app.api.dependencies import get_intake_service
from app.core.config import settings
from app.db.session import make_engine
from app.worker.celery_app import celery_app


async def _run(job_id: str, final_attempt: bool) -> str:
    engine = make_engine(settings.database_url, settings.echo_sql)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        return await process_intake_job(
            uuid.UUID(job_id), factory, get_intake_service(), final_attempt=final_attempt
        )
    finally:
        await engine.dispose()


@celery_app.task(bind=True, name="ai.run_intake_job", max_retries=settings.celery_max_retries)
def run_intake_job(self, job_id: str) -> str:
    final_attempt = self.request.retries >= self.max_retries
    try:
        return asyncio.run(_run(job_id, final_attempt))
    except RetryableJobError as exc:
        countdown = min(2**self.request.retries * 5, 300)
        raise self.retry(exc=exc, countdown=countdown, jitter=True) from exc
