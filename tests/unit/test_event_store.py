import asyncio
import os
import time
import uuid

import boto3
import pytest
from moto import mock_aws

from app.webhooks.store import DynamoEventStore
from app.webhooks.tables import ensure_tables
from tests.fakes import InMemoryEventStore

EVENTS = "events"
DELIVERIES = "deliveries"


@pytest.fixture
def dynamo_client():
    with mock_aws():
        client = boto3.client("dynamodb", region_name="eu-central-1")
        ensure_tables(client, EVENTS, DELIVERIES)
        yield client


DYNAMO_LOCAL = os.environ.get("TEST_DYNAMODB_ENDPOINT")


@pytest.fixture
def dynamo_local_client():
    if not DYNAMO_LOCAL:
        pytest.skip("TEST_DYNAMODB_ENDPOINT is not set")
    client = boto3.client(
        "dynamodb",
        region_name="eu-central-1",
        endpoint_url=DYNAMO_LOCAL,
        aws_access_key_id="local",
        aws_secret_access_key="local",
    )
    suffix = uuid.uuid4().hex[:8]
    events, deliveries = f"events_{suffix}", f"deliveries_{suffix}"
    ensure_tables(client, events, deliveries)
    yield client, events
    client.delete_table(TableName=events)
    client.delete_table(TableName=deliveries)


@pytest.fixture(params=["memory", "dynamo", "dynamo-local"])
def store(request):
    if request.param == "memory":
        return InMemoryEventStore()
    if request.param == "dynamo-local":
        client, table = request.getfixturevalue("dynamo_local_client")
        return DynamoEventStore(client, table)
    return DynamoEventStore(request.getfixturevalue("dynamo_client"), EVENTS)


async def test_first_claim_wins_second_loses(store):
    assert await store.claim("e1", ttl_seconds=60) is True
    assert await store.claim("e1", ttl_seconds=60) is False


async def test_concurrent_claims_of_one_event_have_exactly_one_winner(store):
    results = await asyncio.gather(*(store.claim("e1", ttl_seconds=60) for _ in range(10)))
    assert results.count(True) == 1


async def test_different_events_do_not_conflict(store):
    assert await store.claim("e1", ttl_seconds=60) is True
    assert await store.claim("e2", ttl_seconds=60) is True


async def test_expired_event_can_be_claimed_again_even_before_ttl_cleanup(store):
    assert await store.claim("e1", ttl_seconds=-10) is True
    assert await store.claim("e1", ttl_seconds=60) is True


async def test_attach_job_marks_processed(store):
    await store.claim("e1", ttl_seconds=60)
    job_id = uuid.uuid4()

    await store.attach_job("e1", job_id)

    item = await store.get("e1")
    assert item["status"] == "processed"
    assert item["job_id"] == str(job_id)


async def test_release_allows_retry(store):
    await store.claim("e1", ttl_seconds=60)
    await store.release("e1")
    assert await store.get("e1") is None
    assert await store.claim("e1", ttl_seconds=60) is True


async def test_get_unknown_event_is_none(store):
    assert await store.get("nope") is None


async def test_claim_stores_expiry_for_ttl(store):
    await store.claim("e1", ttl_seconds=100)
    item = await store.get("e1")
    assert item["status"] == "received"
    assert time.time() + 90 < item["expires_at"] <= time.time() + 101


def test_ensure_tables_is_idempotent(dynamo_client):
    assert ensure_tables(dynamo_client, EVENTS, DELIVERIES) == []


def test_events_table_has_ttl_enabled(dynamo_client):
    ttl = dynamo_client.describe_time_to_live(TableName=EVENTS)["TimeToLiveDescription"]
    assert ttl["AttributeName"] == "expires_at"
    assert ttl["TimeToLiveStatus"] in {"ENABLED", "ENABLING"}


def test_deliveries_table_has_composite_key_and_status_index(dynamo_client):
    table = dynamo_client.describe_table(TableName=DELIVERIES)["Table"]
    assert [k["AttributeName"] for k in table["KeySchema"]] == ["triage_id", "attempt"]
    assert table["GlobalSecondaryIndexes"][0]["IndexName"] == "status-time-index"
