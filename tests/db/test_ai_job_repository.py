# Фаза 3: репозиторій AI-завдань (атомарний claim, ідемпотентний finish)
import uuid

import pytest

from app.models.ai_job import JobStatus
from app.repositories.ai_job_repo import AIJobRepository


@pytest.fixture
async def job(session, make_vet):
    vet = await make_vet()
    return await AIJobRepository(session).add(vet_id=vet.id, kind="intake", input_text="hi")


async def test_new_job_is_queued(job):
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 0
    assert isinstance(job.id, uuid.UUID)


async def test_claim_moves_to_running_and_counts_attempt(session, job):
    repo = AIJobRepository(session)
    claimed = await repo.claim(job.id)
    assert claimed.status == JobStatus.RUNNING
    assert claimed.attempts == 1
    assert claimed.started_at is not None


async def test_claim_again_while_running_is_allowed_for_redelivery(session, job):
    repo = AIJobRepository(session)
    await repo.claim(job.id)
    again = await repo.claim(job.id)
    assert again is not None
    assert again.attempts == 2


async def test_claim_unknown_job_returns_none(session):
    assert await AIJobRepository(session).claim(uuid.uuid4()) is None


async def test_finish_succeeded_stores_result(session, job):
    repo = AIJobRepository(session)
    await repo.claim(job.id)
    assert await repo.finish(job.id, status=JobStatus.SUCCEEDED, result={"a": 1}) is True
    done = await repo.get(job.id)
    await session.refresh(done)
    assert done.status == JobStatus.SUCCEEDED
    assert done.result == {"a": 1}
    assert done.finished_at is not None


async def test_finished_job_cannot_be_claimed_or_finished_again(session, job):
    """Повторна доставка повідомлення після успіху не повинна виконати роботу вдруге."""
    repo = AIJobRepository(session)
    await repo.claim(job.id)
    await repo.finish(job.id, status=JobStatus.SUCCEEDED, result={"a": 1})
    assert await repo.claim(job.id) is None
    assert await repo.finish(job.id, status=JobStatus.FAILED, error="late") is False


async def test_finish_without_claim_does_nothing(session, job):
    repo = AIJobRepository(session)
    assert await repo.finish(job.id, status=JobStatus.SUCCEEDED, result={}) is False


async def test_get_for_vet_hides_other_vets_jobs(session, job, make_vet):
    other = await make_vet(email="other@example.com")
    repo = AIJobRepository(session)
    assert await repo.get_for_vet(job.id, job.vet_id) is not None
    assert await repo.get_for_vet(job.id, other.id) is None
