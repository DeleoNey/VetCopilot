import json
import logging
import shutil
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

import boto3
import pytest
import yaml
from moto import mock_aws

from app.core.logging_setup import request_id_var
from app.events.publisher import (
    SOURCE,
    TRIAGE_COMPLETED,
    VISIT_CREATED,
    EventBridgePublisher,
)
from lambdas.daily_summary.handler import handler as summary_handler
from lambdas.notify_vet.handler import handler as notify_handler

ROOT = Path(__file__).resolve().parents[2]
REGION = "eu-central-1"
NOTIFICATIONS = "notifications"
SUMMARIES = "summaries"


class RecordingSns:
    def __init__(self) -> None:
        self.published: list[dict] = []

    def publish(self, **kwargs):
        self.published.append(kwargs)


@pytest.fixture(autouse=True)
def lambda_env(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_REGION", REGION)
    monkeypatch.setenv("NOTIFICATIONS_TABLE", NOTIFICATIONS)
    monkeypatch.setenv("SUMMARIES_TABLE", SUMMARIES)
    monkeypatch.delenv("ALERT_TOPIC_ARN", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)


@pytest.fixture
def aws():
    with mock_aws():
        dynamodb = boto3.client("dynamodb", region_name=REGION)
        dynamodb.create_table(
            TableName=NOTIFICATIONS,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": "vet_id", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
                {"AttributeName": "day", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "vet_id", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "day-index",
                    "KeySchema": [
                        {"AttributeName": "day", "KeyType": "HASH"},
                        {"AttributeName": "sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        )
        dynamodb.create_table(
            TableName=SUMMARIES,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[{"AttributeName": "day", "AttributeType": "S"}],
            KeySchema=[{"AttributeName": "day", "KeyType": "HASH"}],
        )
        events = boto3.client("events", region_name=REGION)
        sqs = boto3.client("sqs", region_name=REGION)
        events.create_event_bus(Name="vet")
        dlq = sqs.create_queue(QueueName="dlq")["QueueUrl"]
        dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["QueueArn"])["Attributes"][
            "QueueArn"
        ]
        queue = sqs.create_queue(
            QueueName="notifications",
            Attributes={
                "VisibilityTimeout": "0",
                "RedrivePolicy": json.dumps(
                    {"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "2"}
                ),
            },
        )["QueueUrl"]
        queue_arn = sqs.get_queue_attributes(QueueUrl=queue, AttributeNames=["QueueArn"])[
            "Attributes"
        ]["QueueArn"]
        events.put_rule(
            Name="notify",
            EventBusName="vet",
            EventPattern=json.dumps(
                {"source": [SOURCE], "detail-type": [TRIAGE_COMPLETED, VISIT_CREATED]}
            ),
        )
        events.put_targets(
            Rule="notify", EventBusName="vet", Targets=[{"Id": "q", "Arn": queue_arn}]
        )
        yield {
            "dynamodb": dynamodb,
            "events": events,
            "sqs": sqs,
            "queue": queue,
            "dlq": dlq,
        }


def drain(aws_env, queue_key="queue") -> list[dict]:
    response = aws_env["sqs"].receive_message(QueueUrl=aws_env[queue_key], MaxNumberOfMessages=10)
    return [{"messageId": m["MessageId"], "body": m["Body"]} for m in response.get("Messages", [])]


def stored(aws_env, table=NOTIFICATIONS) -> list[dict]:
    return aws_env["dynamodb"].scan(TableName=table)["Items"]


async def publish(aws_env, event_type, detail):
    await EventBridgePublisher(aws_env["events"], "vet").publish(event_type, detail)


TRIAGE_DETAIL = {
    "triage_id": "t-1",
    "vet_id": 7,
    "level": "urgent",
    "confidence": 0.9,
    "needs_human_review": True,
    "reviewed": True,
}


async def test_triage_completed_flows_from_eventbridge_through_sqs_to_dynamodb(aws, caplog):
    token = request_id_var.set("req-abc")
    try:
        await publish(aws, TRIAGE_COMPLETED, TRIAGE_DETAIL)
    finally:
        request_id_var.reset(token)
    records = drain(aws)
    assert len(records) == 1

    with caplog.at_level(logging.INFO):
        result = notify_handler({"Records": records}, None, dynamodb=aws["dynamodb"])

    assert result == {"batchItemFailures": []}
    [item] = stored(aws)
    assert item["vet_id"]["S"] == "7"
    assert item["type"]["S"] == TRIAGE_COMPLETED
    assert item["level"]["S"] == "urgent"
    assert item["request_id"]["S"] == "req-abc"
    assert any("req-abc" in r.getMessage() for r in caplog.records)


async def test_visit_created_is_stored_too(aws):
    await publish(aws, VISIT_CREATED, {"visit_id": 1, "pet_id": 2, "vet_id": 7})
    notify_handler({"Records": drain(aws)}, None, dynamodb=aws["dynamodb"])
    [item] = stored(aws)
    assert item["type"]["S"] == VISIT_CREATED
    assert "level" not in item


async def test_events_not_matching_the_rule_never_reach_the_queue(aws):
    await publish(aws, "something.else", {"vet_id": 7})
    assert drain(aws) == []


async def test_other_source_does_not_match_rule(aws):
    aws["events"].put_events(
        Entries=[
            {
                "EventBusName": "vet",
                "Source": "someone.else",
                "DetailType": TRIAGE_COMPLETED,
                "Detail": json.dumps(TRIAGE_DETAIL),
            }
        ]
    )
    assert drain(aws) == []


async def test_redelivered_message_is_stored_once(aws, caplog):
    await publish(aws, TRIAGE_COMPLETED, TRIAGE_DETAIL)
    records = drain(aws)

    with caplog.at_level(logging.INFO):
        notify_handler({"Records": records}, None, dynamodb=aws["dynamodb"])
        result = notify_handler({"Records": records}, None, dynamodb=aws["dynamodb"])

    assert result == {"batchItemFailures": []}
    assert len(stored(aws)) == 1
    assert any("duplicate" in r.getMessage() for r in caplog.records)


async def test_urgent_triage_sends_one_alert_even_when_redelivered(aws, monkeypatch):
    monkeypatch.setenv("ALERT_TOPIC_ARN", "arn:aws:sns:eu-central-1:1:alerts")
    sns = RecordingSns()
    await publish(aws, TRIAGE_COMPLETED, TRIAGE_DETAIL)
    records = drain(aws)

    notify_handler({"Records": records}, None, dynamodb=aws["dynamodb"], sns=sns)
    notify_handler({"Records": records}, None, dynamodb=aws["dynamodb"], sns=sns)

    assert len(sns.published) == 1
    message = json.loads(sns.published[0]["Message"])
    assert message["triage_id"] == "t-1"
    assert "reasons" not in message


async def test_routine_triage_and_visits_send_no_alert(aws, monkeypatch):
    monkeypatch.setenv("ALERT_TOPIC_ARN", "arn:aws:sns:eu-central-1:1:alerts")
    sns = RecordingSns()
    await publish(aws, TRIAGE_COMPLETED, TRIAGE_DETAIL | {"level": "routine"})
    await publish(aws, VISIT_CREATED, {"visit_id": 1, "pet_id": 2, "vet_id": 7})

    notify_handler({"Records": drain(aws)}, None, dynamodb=aws["dynamodb"], sns=sns)

    assert sns.published == []
    assert len(stored(aws)) == 2


async def test_bad_record_is_reported_without_blocking_good_ones(aws):
    await publish(aws, TRIAGE_COMPLETED, TRIAGE_DETAIL)
    good = drain(aws)
    bad = {"messageId": "bad-1", "body": "not json"}

    result = notify_handler({"Records": [bad, *good]}, None, dynamodb=aws["dynamodb"])

    assert result == {"batchItemFailures": [{"itemIdentifier": "bad-1"}]}
    assert len(stored(aws)) == 1


async def test_message_that_keeps_failing_ends_up_in_dead_letter_queue(aws):
    aws["sqs"].send_message(QueueUrl=aws["queue"], MessageBody="poison")

    for _ in range(2):
        records = drain(aws)
        result = notify_handler({"Records": records}, None, dynamodb=aws["dynamodb"])
        assert len(result["batchItemFailures"]) == 1
    assert drain(aws) == []

    [dead] = drain(aws, "dlq")
    assert dead["body"] == "poison"


def seed(aws_env, vet, day, kind, level=None):
    item = {
        "vet_id": {"S": str(vet)},
        "sk": {"S": f"{day}T10:00:00Z#{uuid.uuid4()}"},
        "day": {"S": day},
        "type": {"S": kind},
    }
    if level:
        item["level"] = {"S": level}
    aws_env["dynamodb"].put_item(TableName=NOTIFICATIONS, Item=item)


def summary_for(aws_env, day):
    return aws_env["dynamodb"].get_item(TableName=SUMMARIES, Key={"day": {"S": day}})["Item"]


def test_daily_summary_counts_yesterdays_events(aws):
    for level in ("urgent", "urgent", "routine"):
        seed(aws, 1, "2026-12-08", TRIAGE_COMPLETED, level)
    seed(aws, 2, "2026-12-08", VISIT_CREATED)
    seed(aws, 1, "2026-12-07", VISIT_CREATED)

    result = summary_handler(
        {}, None, dynamodb=aws["dynamodb"], now=datetime(2026, 12, 9, 6, tzinfo=UTC)
    )

    assert result["day"] == "2026-12-08"
    assert result["stats"]["events"] == 4
    assert result["stats"]["triage_by_level"] == {"urgent": 2, "routine": 1}
    assert result["stats"]["by_type"] == {TRIAGE_COMPLETED: 3, VISIT_CREATED: 1}
    assert result["stats"]["vets_involved"] == 2
    assert "4 events" in result["summary"]
    assert summary_for(aws, "2026-12-08")["summary"]["S"] == result["summary"]


def test_daily_summary_accepts_explicit_day_and_empty_days(aws):
    result = summary_handler({"day": "2026-01-01"}, None, dynamodb=aws["dynamodb"])
    assert result["stats"]["events"] == 0
    assert "no activity" in result["summary"]


def test_daily_summary_uses_injected_summarizer(aws):
    seed(aws, 1, "2026-12-08", VISIT_CREATED)
    seen = {}

    def summarizer(stats):
        seen.update(stats)
        return "custom text"

    result = summary_handler(
        {"day": "2026-12-08"}, None, dynamodb=aws["dynamodb"], summarizer=summarizer
    )

    assert result["summary"] == "custom text"
    assert seen["events"] == 1
    assert "payload" not in json.dumps(seen)


def test_daily_summary_falls_back_to_plain_text_when_llm_is_unreachable(aws, monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:1/v1")
    seed(aws, 1, "2026-12-08", VISIT_CREATED)

    result = summary_handler({"day": "2026-12-08"}, None, dynamodb=aws["dynamodb"])

    assert "1 events" in result["summary"]


class _TagLoader(yaml.SafeLoader):
    pass


def _any_tag(loader, suffix, node):
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_scalar(node)


_TagLoader.add_multi_constructor("!", _any_tag)


def template() -> dict:
    return yaml.load((ROOT / "infra" / "template.yaml").read_text(), Loader=_TagLoader)


def test_template_rule_matches_the_event_types_the_app_publishes():
    pattern = template()["Resources"]["NotificationRule"]["Properties"]["EventPattern"]
    assert pattern["source"] == [SOURCE]
    assert set(pattern["detail-type"]) == {TRIAGE_COMPLETED, VISIT_CREATED}


def test_template_has_dead_letter_queue_and_partial_batch_responses():
    resources = template()["Resources"]
    assert resources["NotificationsQueue"]["Properties"]["RedrivePolicy"]["maxReceiveCount"] == 3
    mapping = resources["NotifyVetFunction"]["Properties"]["Events"]["FromQueue"]["Properties"]
    assert mapping["FunctionResponseTypes"] == ["ReportBatchItemFailures"]


def test_template_queue_visibility_is_not_shorter_than_function_timeout():
    resources = template()
    timeout = resources["Globals"]["Function"]["Timeout"]
    assert (
        resources["Resources"]["NotificationsQueue"]["Properties"]["VisibilityTimeout"] >= timeout
    )


@pytest.mark.skipif(shutil.which("cfn-lint") is None, reason="cfn-lint is not installed")
def test_template_passes_cfn_lint():
    result = subprocess.run(
        ["cfn-lint", str(ROOT / "infra" / "template.yaml")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout
