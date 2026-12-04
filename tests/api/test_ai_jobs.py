import uuid

import pytest
from sqlalchemy import select

from app.api.dependencies import get_job_queue
from app.core.security import create_access_token
from app.main import app
from app.models import AIJob, JobStatus, User

SUBMIT = "/api/v1/ai/intake/async"


class RecordingQueue:
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[uuid.UUID] = []
        self.error = error

    async def enqueue_intake(self, job_id: uuid.UUID) -> None:
        if self.error:
            raise self.error
        self.sent.append(job_id)


@pytest.fixture
def queue():
    q = RecordingQueue()
    app.dependency_overrides[get_job_queue] = lambda: q
    return q


async def test_submit_returns_202_and_enqueues(client, queue, db):
    response = await client.post(SUBMIT, json={"text": "Rex coughs"})

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert queue.sent == [uuid.UUID(body["job_id"])]
    job = await db.get(AIJob, uuid.UUID(body["job_id"]))
    assert job.status == JobStatus.QUEUED


async def test_submit_stores_redacted_text(client, queue, db):
    await client.post(SUBMIT, json={"text": "call +380671234567 or a@b.com"})

    job = (await db.execute(select(AIJob))).scalar_one()
    assert "380671234567" not in job.input_text
    assert "a@b.com" not in job.input_text


async def test_submit_requires_auth(anon_client, queue):
    response = await anon_client.post(SUBMIT, json={"text": "x"})
    assert response.status_code == 401


async def test_submit_validates_text(client, queue):
    response = await client.post(SUBMIT, json={"text": "   "})
    assert response.status_code == 422


async def test_enqueue_failure_returns_503_and_marks_job_failed(client, db):
    app.dependency_overrides[get_job_queue] = lambda: RecordingQueue(error=ConnectionError("down"))

    response = await client.post(SUBMIT, json={"text": "Rex coughs"})

    assert response.status_code == 503
    job = (await db.execute(select(AIJob))).scalar_one()
    await db.refresh(job)
    assert job.status == JobStatus.FAILED
    assert job.error == "queue unavailable"


async def test_get_job_returns_status(client, queue):
    job_id = (await client.post(SUBMIT, json={"text": "Rex coughs"})).json()["job_id"]

    response = await client.get(f"/api/v1/ai/jobs/{job_id}")

    assert response.status_code == 200
    assert response.json()["job_id"] == job_id
    assert response.json()["status"] == "queued"
    assert response.json()["result"] is None


async def test_get_job_returns_result_when_succeeded(client, queue, db):
    job_id = (await client.post(SUBMIT, json={"text": "Rex coughs"})).json()["job_id"]
    job = await db.get(AIJob, uuid.UUID(job_id))
    job.status = JobStatus.SUCCEEDED
    job.result = {
        "draft": {"symptoms": ["cough"]},
        "meta": {
            "model": "m",
            "prompt_version": "intake_v1",
            "prompt_tokens": 1,
            "completion_tokens": 1,
            "latency_ms": 1.0,
            "attempts": 1,
            "cached": False,
        },
    }
    await db.commit()

    body = (await client.get(f"/api/v1/ai/jobs/{job_id}")).json()

    assert body["status"] == "succeeded"
    assert body["result"]["draft"]["symptoms"] == ["cough"]


async def test_get_unknown_job_is_404(client, queue):
    response = await client.get(f"/api/v1/ai/jobs/{uuid.uuid4()}")
    assert response.status_code == 404


async def test_get_job_of_another_vet_is_404(client, queue, db):
    job_id = (await client.post(SUBMIT, json={"text": "Rex coughs"})).json()["job_id"]
    other = User(name="Other", email="other@example.com")
    db.add(other)
    await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    response = await client.get(f"/api/v1/ai/jobs/{job_id}", headers=headers)

    assert response.status_code == 404


async def test_get_job_with_invalid_uuid_is_422(client, queue):
    response = await client.get("/api/v1/ai/jobs/not-a-uuid")
    assert response.status_code == 422
