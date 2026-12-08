import asyncio
import json
import time
import uuid

import pytest
from sqlalchemy import func, select

from app.api.dependencies import get_event_store, get_job_queue
from app.core.config import settings
from app.core.webhook_signature import compute_signature
from app.main import app
from app.models import AIJob
from app.webhooks.store import InMemoryEventStore

URL = "/api/v1/webhooks/messages"
SECRET = "unit-test-webhook-secret"


class RecordingQueue:
    def __init__(self) -> None:
        self.sent: list[uuid.UUID] = []
        self.fail = False

    async def enqueue_intake(self, job_id: uuid.UUID) -> None:
        if self.fail:
            raise ConnectionError("down")
        self.sent.append(job_id)


@pytest.fixture
def queue():
    q = RecordingQueue()
    app.dependency_overrides[get_job_queue] = lambda: q
    return q


@pytest.fixture
def events():
    store = InMemoryEventStore()
    app.dependency_overrides[get_event_store] = lambda: store
    return store


@pytest.fixture(autouse=True)
def secret(monkeypatch):
    monkeypatch.setattr(settings, "webhook_secret", SECRET)


def payload(**overrides) -> dict:
    return {"event_id": "evt-1", "vet_id": 1, "text": "Rex has been coughing"} | overrides


def signed_request(data: dict, *, secret: str = SECRET, timestamp: int | None = None):
    body = json.dumps(data).encode()
    ts = str(int(time.time()) if timestamp is None else timestamp)
    headers = {
        "X-Timestamp": ts,
        "X-Signature": compute_signature(secret, ts, body),
        "Content-Type": "application/json",
    }
    return {"content": body, "headers": headers}


async def count_jobs(db) -> int:
    return (await db.execute(select(func.count()).select_from(AIJob))).scalar_one()


async def test_valid_webhook_creates_job_and_enqueues(anon_client, vet, queue, events, db):
    response = await anon_client.post(URL, **signed_request(payload()))

    assert response.status_code == 202
    body = response.json()
    assert body["duplicate"] is False
    assert queue.sent == [uuid.UUID(body["job_id"])]
    assert await count_jobs(db) == 1
    assert (await events.get("evt-1"))["status"] == "processed"


async def test_second_delivery_of_same_event_is_ignored(anon_client, vet, queue, events, db):
    request = signed_request(payload())
    first = await anon_client.post(URL, **request)
    second = await anon_client.post(URL, **request)

    assert first.status_code == second.status_code == 202
    assert second.json() == {"event_id": "evt-1", "job_id": None, "duplicate": True}
    assert len(queue.sent) == 1
    assert await count_jobs(db) == 1


async def test_simultaneous_double_delivery_creates_one_job(anon_client, vet, queue, events, db):
    request = signed_request(payload())

    responses = await asyncio.gather(
        anon_client.post(URL, **request), anon_client.post(URL, **request)
    )

    assert sorted(r.json()["duplicate"] for r in responses) == [False, True]
    assert await count_jobs(db) == 1


async def test_forged_signature_is_401_and_creates_nothing(anon_client, vet, queue, events, db):
    response = await anon_client.post(URL, **signed_request(payload(), secret="attacker"))

    assert response.status_code == 401
    assert await count_jobs(db) == 0
    assert queue.sent == []
    assert await events.get("evt-1") is None


async def test_missing_signature_is_401(anon_client, vet, queue, events):
    response = await anon_client.post(URL, content=json.dumps(payload()).encode())
    assert response.status_code == 401


async def test_replayed_old_request_is_401(anon_client, vet, queue, events, db):
    old = int(time.time()) - 3600
    response = await anon_client.post(URL, **signed_request(payload(), timestamp=old))

    assert response.status_code == 401
    assert await count_jobs(db) == 0


async def test_body_modified_after_signing_is_401(anon_client, vet, queue, events):
    request = signed_request(payload())
    request["content"] = json.dumps(payload(text="something else")).encode()
    assert (await anon_client.post(URL, **request)).status_code == 401


@pytest.mark.parametrize("configured", ["", "change-me-shared-webhook-secret"])
async def test_unconfigured_secret_rejects_everything(
    anon_client, vet, queue, events, monkeypatch, configured
):
    monkeypatch.setattr(settings, "webhook_secret", configured)
    response = await anon_client.post(URL, **signed_request(payload(), secret=configured))
    assert response.status_code == 503


async def test_unknown_vet_is_422(anon_client, vet, queue, events):
    response = await anon_client.post(URL, **signed_request(payload(vet_id=99)))
    assert response.status_code == 422
    assert await events.get("evt-1") is None


@pytest.mark.parametrize(
    "bad",
    [
        {"text": "  "},
        {"event_id": ""},
        {"event_id": "has space"},
        {"vet_id": 0},
        {"extra": 1},
    ],
)
async def test_invalid_payload_is_422(anon_client, vet, queue, events, bad):
    response = await anon_client.post(URL, **signed_request(payload(**bad)))
    assert response.status_code == 422


async def test_malformed_json_with_valid_signature_is_422(anon_client, vet, queue, events):
    body = b"not json"
    ts = str(int(time.time()))
    headers = {"X-Timestamp": ts, "X-Signature": compute_signature(SECRET, ts, body)}
    assert (await anon_client.post(URL, content=body, headers=headers)).status_code == 422


async def test_queue_failure_releases_event_so_sender_can_retry(anon_client, vet, queue, events):
    queue.fail = True
    request = signed_request(payload())

    failed = await anon_client.post(URL, **request)
    queue.fail = False
    retried = await anon_client.post(URL, **request)

    assert failed.status_code == 503
    assert retried.status_code == 202
    assert retried.json()["duplicate"] is False
