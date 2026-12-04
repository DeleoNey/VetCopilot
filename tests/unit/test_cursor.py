# ДЗ 5: непрозорий курсор для keyset-пагінації
import base64
from datetime import UTC, datetime

import pytest

from app.core.exceptions import InvalidCursorError
from app.core.pagination import decode_cursor, encode_cursor


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode()


def test_roundtrip_with_timezone_aware_date():
    moment = datetime(2026, 11, 20, 10, 30, 15, 123456, tzinfo=UTC)
    assert decode_cursor(encode_cursor(moment, 7)) == (moment, 7)


def test_roundtrip_with_naive_date():
    """SQLite повертає дати без часового поясу."""
    moment = datetime(2026, 11, 20, 10, 30, 15)
    assert decode_cursor(encode_cursor(moment, 7)) == (moment, 7)


def test_cursor_is_url_safe_text():
    cursor = encode_cursor(datetime(2026, 1, 1, tzinfo=UTC), 1)
    assert isinstance(cursor, str)
    assert all(ch.isalnum() or ch in "-_=" for ch in cursor)


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "garbage",
        "!!!",
        b64("not json"),
        b64("null"),
        b64("[]"),
        b64('{"i": 1}'),
        b64('{"d": "2026-01-01T00:00:00"}'),
        b64('{"d": "not-a-date", "i": 1}'),
        b64('{"d": null, "i": 1}'),
        b64('{"d": "2026-01-01T00:00:00", "i": "abc"}'),
    ],
)
def test_invalid_cursor_raises_domain_error(cursor):
    with pytest.raises(InvalidCursorError):
        decode_cursor(cursor)
