import json

import boto3
import pytest
from moto import mock_aws

from app.core.logging_setup import request_id_var
from app.events.publisher import (
    SOURCE,
    TRIAGE_COMPLETED,
    VISIT_CREATED,
    EventBridgePublisher,
    NoOpEventPublisher,
    publish_safely,
    triage_completed_detail,
    visit_created_detail,
)
from tests.fakes import InMemoryEventPublisher

RESULT = {
    "level": "urgent",
    "confidence": 0.9,
    "needs_human_review": True,
    "reviewed": True,
    "reasons": ["clinical text"],
    "red_flags": ["seizure"],
    "reviewer_note": "private",
}


@pytest.fixture
def request_id():
    token = request_id_var.set("req-123")
    yield "req-123"
    request_id_var.reset(token)


async def test_in_memory_publisher_adds_current_request_id(request_id):
    publisher = InMemoryEventPublisher()
    await publisher.publish(VISIT_CREATED, {"visit_id": 1})
    assert publisher.events[0].type == VISIT_CREATED
    assert publisher.events[0].detail == {"visit_id": 1, "request_id": "req-123"}


async def test_noop_publisher_does_nothing():
    assert await NoOpEventPublisher().publish(VISIT_CREATED, {}) is None


def test_triage_detail_has_no_clinical_text():
    detail = triage_completed_detail("t1", 7, RESULT)
    assert detail == {
        "triage_id": "t1",
        "vet_id": 7,
        "level": "urgent",
        "confidence": 0.9,
        "needs_human_review": True,
        "reviewed": True,
    }


def test_visit_detail_shape():
    assert visit_created_detail(1, 2, 3) == {"visit_id": 1, "pet_id": 2, "vet_id": 3}


async def test_eventbridge_publisher_sends_entry_with_source_type_and_request_id(request_id):
    with mock_aws():
        client = boto3.client("events", region_name="eu-central-1")
        client.create_event_bus(Name="vet")
        sqs = boto3.client("sqs", region_name="eu-central-1")
        queue = sqs.create_queue(QueueName="q")["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=queue, AttributeNames=["QueueArn"])["Attributes"][
            "QueueArn"
        ]
        client.put_rule(
            Name="all", EventBusName="vet", EventPattern=json.dumps({"source": [SOURCE]})
        )
        client.put_targets(Rule="all", EventBusName="vet", Targets=[{"Id": "1", "Arn": arn}])

        await EventBridgePublisher(client, "vet").publish(TRIAGE_COMPLETED, {"vet_id": 1})

        [message] = sqs.receive_message(QueueUrl=queue)["Messages"]
    envelope = json.loads(message["Body"])
    assert envelope["source"] == SOURCE
    assert envelope["detail-type"] == TRIAGE_COMPLETED
    assert envelope["detail"] == {"vet_id": 1, "request_id": "req-123"}


async def test_eventbridge_publisher_raises_when_entry_is_rejected():
    class Rejecting:
        def put_events(self, Entries):
            return {"FailedEntryCount": 1, "Entries": [{"ErrorCode": "ThrottlingException"}]}

    with pytest.raises(RuntimeError, match="ThrottlingException"):
        await EventBridgePublisher(Rejecting(), "vet").publish(VISIT_CREATED, {})


async def test_publish_safely_swallows_errors():
    class Broken:
        async def publish(self, event_type, detail):
            raise ConnectionError("down")

    await publish_safely(Broken(), VISIT_CREATED, {})
