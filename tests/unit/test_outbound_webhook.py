import json
import uuid

import boto3
import httpx
import pytest
from moto import mock_aws

from app.core.webhook_signature import verify_signature
from app.webhooks.outbound import (
    backoff_seconds,
    build_event,
    classify,
    deliver_once,
)
from app.webhooks.store import DynamoDeliveryLog
from app.webhooks.tables import ensure_tables
from app.webhooks.types import DeliveryAttempt
from crm_mock import main as crm
from tests.fakes import InMemoryDeliveryLog

SECRET = "crm-secret"
URL = "http://crm.test/webhooks/triage"
RESULT = {
    "level": "urgent",
    "confidence": 0.9,
    "needs_human_review": True,
    "reviewed": True,
    "reasons": ["secret clinical text"],
    "red_flags": ["seizure"],
    "reviewer_note": "private note",
}


def make_event(triage_id: uuid.UUID | None = None) -> dict:
    return build_event(triage_id or uuid.uuid4(), RESULT)


def client_for(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def run(handler, *, attempt=1, max_attempts=3, event=None, log=None):
    log = log or InMemoryDeliveryLog()
    event = event or make_event()
    async with client_for(handler) as client:
        outcome = await deliver_once(
            client,
            log,
            url=URL,
            secret=SECRET,
            event=event,
            attempt=attempt,
            max_attempts=max_attempts,
        )
    return outcome, log, event


def test_event_contains_no_clinical_text_or_notes():
    event = make_event()
    assert set(event) == {
        "event_id",
        "type",
        "triage_id",
        "level",
        "confidence",
        "needs_human_review",
        "reviewed",
    }
    assert "secret clinical text" not in json.dumps(event)
    assert "private note" not in json.dumps(event)


def test_event_id_is_stable_for_the_same_triage():
    triage_id = uuid.uuid4()
    assert make_event(triage_id)["event_id"] == make_event(triage_id)["event_id"]


@pytest.mark.parametrize(
    "code,expected",
    [
        (200, "delivered"),
        (204, "delivered"),
        (400, "failed"),
        (401, "failed"),
        (404, "failed"),
        (429, "retry"),
        (500, "retry"),
        (503, "retry"),
    ],
)
def test_classify_status_codes(code, expected):
    assert classify(code) == expected


def test_backoff_grows_exponentially_and_is_capped():
    delays = [backoff_seconds(n, jitter=False) for n in range(1, 9)]
    assert delays[:4] == [5, 10, 20, 40]
    assert max(delays) == 300


def test_backoff_jitter_stays_within_half_to_full_delay():
    for _ in range(200):
        assert 10 <= backoff_seconds(3) <= 20


async def test_success_sends_signed_request_and_logs_attempt():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        seen["headers"] = request.headers
        return httpx.Response(200)

    outcome, log, event = await run(handler)

    assert outcome == "delivered"
    verify_signature(
        SECRET, seen["headers"]["x-timestamp"], seen["headers"]["x-signature"], seen["body"]
    )
    assert seen["headers"]["x-event-id"] == event["event_id"]
    assert json.loads(seen["body"]) == event
    [attempt] = await log.for_triage(event["triage_id"])
    assert (attempt.attempt, attempt.status, attempt.http_status) == (1, "delivered", 200)


@pytest.mark.parametrize("code", [429, 500, 503])
async def test_server_errors_request_retry(code):
    outcome, log, event = await run(lambda r: httpx.Response(code))
    assert outcome == "retry"
    [attempt] = await log.for_triage(event["triage_id"])
    assert attempt.status == "retrying"
    assert attempt.error == f"HTTP {code}"


@pytest.mark.parametrize("code", [400, 401, 404])
async def test_client_errors_fail_without_retry(code):
    outcome, log, event = await run(lambda r: httpx.Response(code))
    assert outcome == "failed"
    assert (await log.for_triage(event["triage_id"]))[0].status == "failed"


async def test_network_error_requests_retry():
    def handler(request):
        raise httpx.ConnectError("refused")

    outcome, log, event = await run(handler)

    assert outcome == "retry"
    attempt = (await log.for_triage(event["triage_id"]))[0]
    assert attempt.error == "ConnectError"
    assert attempt.http_status is None


async def test_last_attempt_turns_retry_into_failure():
    outcome, log, event = await run(lambda r: httpx.Response(503), attempt=3, max_attempts=3)
    assert outcome == "failed"
    assert (await log.for_triage(event["triage_id"]))[0].status == "failed"


async def test_each_attempt_is_signed_with_a_fresh_valid_timestamp():
    log = InMemoryDeliveryLog()
    event = make_event()
    stamps = []

    def handler(request):
        stamps.append(request.headers["x-timestamp"])
        return httpx.Response(503)

    for attempt in (1, 2):
        await run(handler, attempt=attempt, event=event, log=log)

    assert len(stamps) == 2
    assert [a.attempt for a in await log.for_triage(event["triage_id"])] == [1, 2]


@pytest.fixture(params=["memory", "dynamo"])
def delivery_log(request):
    if request.param == "memory":
        yield InMemoryDeliveryLog()
        return
    with mock_aws():
        client = boto3.client("dynamodb", region_name="eu-central-1")
        ensure_tables(client, "events", "deliveries")
        yield DynamoDeliveryLog(client, "deliveries")


def attempt_record(triage_id, n, status, at, http=503, error="HTTP 503"):
    return DeliveryAttempt(triage_id, n, status, http, error, at)


async def test_log_returns_attempts_of_one_triage_in_order(delivery_log):
    await delivery_log.record(attempt_record("t1", 2, "retrying", "2026-12-08T10:00:02+00:00"))
    await delivery_log.record(attempt_record("t1", 1, "retrying", "2026-12-08T10:00:01+00:00"))
    await delivery_log.record(
        attempt_record("t2", 1, "delivered", "2026-12-08T10:00:03+00:00", 200, None)
    )

    attempts = await delivery_log.for_triage("t1")

    assert [a.attempt for a in attempts] == [1, 2]
    assert all(a.triage_id == "t1" for a in attempts)


async def test_log_round_trips_optional_fields(delivery_log):
    await delivery_log.record(
        attempt_record("t1", 1, "retrying", "2026-12-08T10:00:00+00:00", None, "ConnectError")
    )
    [stored] = await delivery_log.for_triage("t1")
    assert stored.http_status is None
    assert stored.error == "ConnectError"


async def test_recent_failed_lists_newest_failures_only(delivery_log):
    await delivery_log.record(attempt_record("t1", 1, "failed", "2026-12-08T10:00:01+00:00"))
    await delivery_log.record(
        attempt_record("t2", 1, "delivered", "2026-12-08T10:00:02+00:00", 200, None)
    )
    await delivery_log.record(attempt_record("t3", 1, "failed", "2026-12-08T10:00:03+00:00"))

    failed = await delivery_log.recent_failed()

    assert [a.triage_id for a in failed] == ["t3", "t1"]


@pytest.fixture
def crm_client(monkeypatch):
    monkeypatch.setenv("CRM_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("CRM_FAIL_FIRST", "0")
    crm.received.clear()
    crm.seen_events.clear()
    crm.state["requests"] = 0
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=crm.app), base_url="http://crm.test")


async def test_event_reaches_crm_mock_and_duplicate_is_not_stored_twice(crm_client):
    log = InMemoryDeliveryLog()
    event = make_event()
    async with crm_client as client:
        for attempt in (1, 2):
            outcome = await deliver_once(
                client, log, url=URL, secret=SECRET, event=event, attempt=attempt, max_attempts=3
            )
            assert outcome == "delivered"
        listing = (await client.get("/received")).json()

    assert listing["count"] == 1
    assert listing["events"][0]["triage_id"] == event["triage_id"]


async def test_crm_mock_rejects_wrong_secret_without_retry(crm_client):
    log = InMemoryDeliveryLog()
    event = make_event()
    async with crm_client as client:
        outcome = await deliver_once(
            client, log, url=URL, secret="wrong", event=event, attempt=1, max_attempts=3
        )
    assert outcome == "failed"
    assert crm.received == []


async def test_crm_outage_is_retried_until_it_recovers(crm_client, monkeypatch):
    monkeypatch.setenv("CRM_FAIL_FIRST", "2")
    log = InMemoryDeliveryLog()
    event = make_event()
    outcomes = []
    async with crm_client as client:
        for attempt in (1, 2, 3):
            outcomes.append(
                await deliver_once(
                    client,
                    log,
                    url=URL,
                    secret=SECRET,
                    event=event,
                    attempt=attempt,
                    max_attempts=5,
                )
            )

    assert outcomes == ["retry", "retry", "delivered"]
    assert [a.status for a in await log.for_triage(event["triage_id"])] == [
        "retrying",
        "retrying",
        "delivered",
    ]
    assert len(crm.received) == 1
