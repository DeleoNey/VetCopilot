import json

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ai.intake import IntakeService
from app.ai.jobs import RetryableJobError, process_intake_job
from app.ai.llm.base import LLMError
from app.ai.llm.fake import FakeLLM
from app.models.ai_job import JobStatus
from app.repositories.ai_job_repo import AIJobRepository

GOOD = json.dumps({"symptoms": ["cough"], "duration_days": 3})


@pytest.fixture
def factory(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def job_id(session, make_vet):
    vet = await make_vet()
    job = await AIJobRepository(session).add(vet_id=vet.id, kind="intake", input_text="Rex coughs")
    await session.commit()
    return job.id


async def reload(factory, job_id):
    async with factory() as session:
        return await AIJobRepository(session).get(job_id)


async def test_success_stores_result(factory, job_id):
    llm = FakeLLM([GOOD])

    outcome = await process_intake_job(job_id, factory, IntakeService(llm), final_attempt=False)

    job = await reload(factory, job_id)
    assert outcome == JobStatus.SUCCEEDED
    assert job.status == JobStatus.SUCCEEDED
    assert job.result["draft"]["symptoms"] == ["cough"]
    assert job.attempts == 1


async def test_redelivery_after_success_does_not_call_llm_again(factory, job_id):
    llm = FakeLLM([GOOD])
    service = IntakeService(llm, cache_size=0)
    await process_intake_job(job_id, factory, service, final_attempt=False)

    outcome = await process_intake_job(job_id, factory, service, final_attempt=False)

    assert outcome == "skipped"
    assert len(llm.calls) == 1


async def test_redelivery_after_worker_crash_runs_again_once(factory, job_id):
    async with factory() as session:
        await AIJobRepository(session).claim(job_id)
        await session.commit()
    llm = FakeLLM([GOOD])

    await process_intake_job(job_id, factory, IntakeService(llm), final_attempt=False)

    job = await reload(factory, job_id)
    assert job.status == JobStatus.SUCCEEDED
    assert job.attempts == 2
    assert len(llm.calls) == 1


async def test_invalid_model_output_fails_without_retry(factory, job_id):
    llm = FakeLLM(["nope", "still nope"])

    outcome = await process_intake_job(job_id, factory, IntakeService(llm), final_attempt=False)

    job = await reload(factory, job_id)
    assert outcome == JobStatus.FAILED
    assert job.status == JobStatus.FAILED
    assert job.error


async def test_llm_down_requests_retry_and_keeps_job_running(factory, job_id):
    llm = FakeLLM([LLMError("down")])

    with pytest.raises(RetryableJobError):
        await process_intake_job(job_id, factory, IntakeService(llm), final_attempt=False)

    assert (await reload(factory, job_id)).status == JobStatus.RUNNING


async def test_llm_down_on_final_attempt_marks_failed(factory, job_id):
    llm = FakeLLM([LLMError("down")])

    outcome = await process_intake_job(job_id, factory, IntakeService(llm), final_attempt=True)

    job = await reload(factory, job_id)
    assert outcome == JobStatus.FAILED
    assert job.status == JobStatus.FAILED
    assert job.error == "LLM service unavailable"
