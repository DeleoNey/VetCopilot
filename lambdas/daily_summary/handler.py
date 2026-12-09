import json
import logging
import os
import urllib.request
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

Summarizer = Callable[[dict[str, Any]], str]


def query_day(dynamodb: Any, table: str, day: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {
        "TableName": table,
        "IndexName": "day-index",
        "KeyConditionExpression": "#d = :day",
        "ExpressionAttributeNames": {"#d": "day"},
        "ExpressionAttributeValues": {":day": {"S": day}},
    }
    while True:
        response = dynamodb.query(**kwargs)
        items.extend(response["Items"])
        if "LastEvaluatedKey" not in response:
            return items
        kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]


def aggregate(day: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    by_type = Counter(i["type"]["S"] for i in items)
    by_level = Counter(i["level"]["S"] for i in items if "level" in i)
    return {
        "day": day,
        "events": len(items),
        "by_type": dict(by_type),
        "triage_by_level": dict(by_level),
        "vets_involved": len({i["vet_id"]["S"] for i in items}),
    }


def plain_summary(stats: dict[str, Any]) -> str:
    if stats["events"] == 0:
        return f"{stats['day']}: no activity."
    levels = stats["triage_by_level"]
    return (
        f"{stats['day']}: {stats['events']} events from {stats['vets_involved']} vets. "
        f"Visits created: {stats['by_type'].get('visit.created', 0)}. "
        f"Triage urgent/soon/routine: {levels.get('urgent', 0)}/"
        f"{levels.get('soon', 0)}/{levels.get('routine', 0)}."
    )


def llm_summary(stats: dict[str, Any]) -> str:
    base_url = os.environ["LLM_BASE_URL"].rstrip("/")
    payload = {
        "model": os.environ.get("LLM_MODEL", "gemma3:4b"),
        "temperature": 0,
        "messages": [
            {
                "role": "system",
                "content": "Write a two-sentence daily summary for a veterinary clinic "
                "manager from these aggregate counts. Do not invent numbers.",
            },
            {"role": "user", "content": json.dumps(stats)},
        ],
    }
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read())["choices"][0]["message"]["content"].strip()


def default_summarizer(stats: dict[str, Any]) -> str:
    if not os.environ.get("LLM_BASE_URL"):
        return plain_summary(stats)
    try:
        return llm_summary(stats)
    except Exception:
        logger.exception(json.dumps({"message": "llm summary failed, using plain summary"}))
        return plain_summary(stats)


def handler(
    event: dict[str, Any],
    context: Any = None,
    *,
    dynamodb: Any = None,
    summarizer: Summarizer | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    region = os.environ.get("AWS_REGION", "eu-central-1")
    endpoint = os.environ.get("DYNAMODB_ENDPOINT") or None
    dynamodb = dynamodb or boto3.client("dynamodb", region_name=region, endpoint_url=endpoint)
    current = now or datetime.now(UTC)
    day = event.get("day") or (current - timedelta(days=1)).strftime("%Y-%m-%d")

    stats = aggregate(day, query_day(dynamodb, os.environ["NOTIFICATIONS_TABLE"], day))
    text = (summarizer or default_summarizer)(stats)
    dynamodb.put_item(
        TableName=os.environ["SUMMARIES_TABLE"],
        Item={
            "day": {"S": day},
            "summary": {"S": text},
            "stats": {"S": json.dumps(stats, sort_keys=True)},
            "created_at": {"S": current.isoformat()},
        },
    )
    logger.info(
        json.dumps({"message": "daily summary stored", "day": day, "events": stats["events"]})
    )
    return {"day": day, "summary": text, "stats": stats}
