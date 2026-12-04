import base64
import json
from datetime import datetime

from app.core.exceptions import InvalidCursorError


def encode_cursor(visit_date: datetime, visit_id: int) -> str:
    raw = json.dumps({"d": visit_date.isoformat(), "i": visit_id})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, int]:
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(data["d"]), int(data["i"])
    except (ValueError, KeyError, TypeError):
        raise InvalidCursorError() from None
