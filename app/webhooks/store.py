import asyncio
import time
import uuid
from typing import Any, Protocol

from botocore.exceptions import ClientError

from app.webhooks.types import DeliveryAttempt


class EventStore(Protocol):
    async def claim(self, event_id: str, *, ttl_seconds: int) -> bool: ...

    async def attach_job(self, event_id: str, job_id: uuid.UUID) -> None: ...

    async def release(self, event_id: str) -> None: ...

    async def get(self, event_id: str) -> dict[str, Any] | None: ...


class InMemoryEventStore:
    def __init__(self) -> None:
        self.items: dict[str, dict[str, Any]] = {}

    async def claim(self, event_id: str, *, ttl_seconds: int) -> bool:
        now = int(time.time())
        existing = self.items.get(event_id)
        if existing and existing["expires_at"] >= now:
            return False
        self.items[event_id] = {
            "event_id": event_id,
            "status": "received",
            "received_at": now,
            "expires_at": now + ttl_seconds,
        }
        return True

    async def attach_job(self, event_id: str, job_id: uuid.UUID) -> None:
        self.items[event_id].update(status="processed", job_id=str(job_id))

    async def release(self, event_id: str) -> None:
        self.items.pop(event_id, None)

    async def get(self, event_id: str) -> dict[str, Any] | None:
        return self.items.get(event_id)


class DynamoEventStore:
    def __init__(self, client: Any, table: str) -> None:
        self.client = client
        self.table = table

    async def claim(self, event_id: str, *, ttl_seconds: int) -> bool:
        return await asyncio.to_thread(self._claim, event_id, ttl_seconds)

    def _claim(self, event_id: str, ttl_seconds: int) -> bool:
        now = int(time.time())
        try:
            self.client.put_item(
                TableName=self.table,
                Item={
                    "event_id": {"S": event_id},
                    "status": {"S": "received"},
                    "received_at": {"N": str(now)},
                    "expires_at": {"N": str(now + ttl_seconds)},
                },
                ConditionExpression="attribute_not_exists(event_id) OR expires_at < :now",
                ExpressionAttributeValues={":now": {"N": str(now)}},
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise
        return True

    async def attach_job(self, event_id: str, job_id: uuid.UUID) -> None:
        await asyncio.to_thread(
            self.client.update_item,
            TableName=self.table,
            Key={"event_id": {"S": event_id}},
            UpdateExpression="SET #s = :processed, job_id = :job",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":processed": {"S": "processed"},
                ":job": {"S": str(job_id)},
            },
        )

    async def release(self, event_id: str) -> None:
        await asyncio.to_thread(
            self.client.delete_item, TableName=self.table, Key={"event_id": {"S": event_id}}
        )

    async def get(self, event_id: str) -> dict[str, Any] | None:
        response = await asyncio.to_thread(
            self.client.get_item,
            TableName=self.table,
            Key={"event_id": {"S": event_id}},
            ConsistentRead=True,
        )
        item = response.get("Item")
        if item is None:
            return None
        return {key: int(value["N"]) if "N" in value else value["S"] for key, value in item.items()}


class DynamoDeliveryLog:
    def __init__(self, client: Any, table: str) -> None:
        self.client = client
        self.table = table

    async def record(self, attempt: DeliveryAttempt) -> None:
        item: dict[str, Any] = {
            "triage_id": {"S": attempt.triage_id},
            "attempt": {"N": str(attempt.attempt)},
            "status": {"S": attempt.status},
            "attempted_at": {"S": attempt.attempted_at},
        }
        if attempt.http_status is not None:
            item["http_status"] = {"N": str(attempt.http_status)}
        if attempt.error:
            item["error"] = {"S": attempt.error}
        await asyncio.to_thread(self.client.put_item, TableName=self.table, Item=item)

    async def for_triage(self, triage_id: str) -> list[DeliveryAttempt]:
        response = await asyncio.to_thread(
            self.client.query,
            TableName=self.table,
            KeyConditionExpression="triage_id = :t",
            ExpressionAttributeValues={":t": {"S": triage_id}},
            ScanIndexForward=True,
        )
        return [_to_attempt(item) for item in response["Items"]]

    async def recent_failed(self, limit: int = 20) -> list[DeliveryAttempt]:
        response = await asyncio.to_thread(
            self.client.query,
            TableName=self.table,
            IndexName="status-time-index",
            KeyConditionExpression="#s = :failed",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":failed": {"S": "failed"}},
            ScanIndexForward=False,
            Limit=limit,
        )
        return [_to_attempt(item) for item in response["Items"]]


def _to_attempt(item: dict[str, Any]) -> DeliveryAttempt:
    return DeliveryAttempt(
        triage_id=item["triage_id"]["S"],
        attempt=int(item["attempt"]["N"]),
        status=item["status"]["S"],
        http_status=int(item["http_status"]["N"]) if "http_status" in item else None,
        error=item["error"]["S"] if "error" in item else None,
        attempted_at=item["attempted_at"]["S"],
    )
