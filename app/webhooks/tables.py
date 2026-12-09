from typing import Any

from botocore.exceptions import ClientError


def make_client(region: str, endpoint_url: str | None) -> Any:
    import boto3

    kwargs: dict[str, Any] = {"region_name": region}
    if endpoint_url:
        kwargs["endpoint_url"] = endpoint_url
    return boto3.client("dynamodb", **kwargs)


def _create(client: Any, **definition: Any) -> bool:
    try:
        client.create_table(BillingMode="PAY_PER_REQUEST", **definition)
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ResourceInUseException":
            return False
        raise
    client.get_waiter("table_exists").wait(TableName=definition["TableName"])
    return True


def ensure_tables(client: Any, events_table: str, deliveries_table: str) -> list[str]:
    created = []
    if _create(
        client,
        TableName=events_table,
        KeySchema=[{"AttributeName": "event_id", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "event_id", "AttributeType": "S"}],
    ):
        created.append(events_table)
        client.update_time_to_live(
            TableName=events_table,
            TimeToLiveSpecification={"Enabled": True, "AttributeName": "expires_at"},
        )
    if _create(
        client,
        TableName=deliveries_table,
        KeySchema=[
            {"AttributeName": "triage_id", "KeyType": "HASH"},
            {"AttributeName": "attempt", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "triage_id", "AttributeType": "S"},
            {"AttributeName": "attempt", "AttributeType": "N"},
            {"AttributeName": "status", "AttributeType": "S"},
            {"AttributeName": "attempted_at", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "status-time-index",
                "KeySchema": [
                    {"AttributeName": "status", "KeyType": "HASH"},
                    {"AttributeName": "attempted_at", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    ):
        created.append(deliveries_table)
    return created
