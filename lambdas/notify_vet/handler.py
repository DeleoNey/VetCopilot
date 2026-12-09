import json
import logging
import os
from typing import Any

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _clients(dynamodb: Any, sns: Any) -> tuple[Any, Any]:
    region = os.environ.get("AWS_REGION", "eu-central-1")
    endpoint = os.environ.get("DYNAMODB_ENDPOINT") or None
    return (
        dynamodb or boto3.client("dynamodb", region_name=region, endpoint_url=endpoint),
        sns or boto3.client("sns", region_name=region),
    )


def build_item(envelope: dict[str, Any]) -> dict[str, Any]:
    detail = envelope["detail"]
    event_id = envelope["id"]
    occurred_at = envelope["time"]
    item: dict[str, Any] = {
        "vet_id": {"S": str(detail["vet_id"])},
        "sk": {"S": f"{occurred_at}#{event_id}"},
        "day": {"S": occurred_at[:10]},
        "event_id": {"S": event_id},
        "type": {"S": envelope["detail-type"]},
        "request_id": {"S": detail.get("request_id", "-")},
        "payload": {"S": json.dumps(detail, sort_keys=True)},
    }
    if "level" in detail:
        item["level"] = {"S": detail["level"]}
    return item


def store_once(dynamodb: Any, table: str, item: dict[str, Any]) -> bool:
    try:
        dynamodb.put_item(
            TableName=table, Item=item, ConditionExpression="attribute_not_exists(sk)"
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise
    return True


def should_alert(envelope: dict[str, Any]) -> bool:
    detail = envelope["detail"]
    return envelope["detail-type"] == "triage.completed" and detail.get("level") == "urgent"


def process_record(
    record: dict[str, Any], *, dynamodb: Any, sns: Any, table: str, topic_arn: str | None
) -> None:
    envelope = json.loads(record["body"])
    request_id = envelope["detail"].get("request_id", "-")
    item = build_item(envelope)
    created = store_once(dynamodb, table, item)
    logger.info(
        json.dumps(
            {
                "message": "notification stored" if created else "duplicate notification ignored",
                "request_id": request_id,
                "event_id": envelope["id"],
                "type": envelope["detail-type"],
            }
        )
    )
    if created and topic_arn and should_alert(envelope):
        sns.publish(
            TopicArn=topic_arn,
            Subject="Urgent triage",
            Message=json.dumps(
                {
                    "triage_id": envelope["detail"]["triage_id"],
                    "vet_id": envelope["detail"]["vet_id"],
                    "request_id": request_id,
                }
            ),
        )


def handler(event: dict[str, Any], context: Any = None, *, dynamodb: Any = None, sns: Any = None):
    dynamodb, sns = _clients(dynamodb, sns)
    table = os.environ["NOTIFICATIONS_TABLE"]
    topic_arn = os.environ.get("ALERT_TOPIC_ARN") or None
    failures = []
    for record in event.get("Records", []):
        try:
            process_record(record, dynamodb=dynamodb, sns=sns, table=table, topic_arn=topic_arn)
        except Exception:
            logger.exception(
                json.dumps({"message": "record failed", "message_id": record.get("messageId")})
            )
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
