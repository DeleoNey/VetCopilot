import pytest

from app.core.exceptions import InvalidSignatureError
from app.core.webhook_signature import compute_signature, verify_signature

SECRET = "shared-secret"
BODY = b'{"event_id":"e1"}'
NOW = 1_800_000_000


def signed(timestamp: int = NOW, body: bytes = BODY, secret: str = SECRET) -> tuple[str, str]:
    ts = str(timestamp)
    return ts, compute_signature(secret, ts, body)


def test_valid_signature_passes():
    ts, sig = signed()
    verify_signature(SECRET, ts, sig, BODY, now=NOW)


def test_signature_has_expected_format():
    assert signed()[1].startswith("sha256=")


@pytest.mark.parametrize("headers", [(None, "sha256=x"), ("1", None), (None, None), ("", "")])
def test_missing_headers_are_rejected(headers):
    with pytest.raises(InvalidSignatureError):
        verify_signature(SECRET, headers[0], headers[1], BODY, now=NOW)


def test_tampered_body_is_rejected():
    ts, sig = signed()
    with pytest.raises(InvalidSignatureError):
        verify_signature(SECRET, ts, sig, BODY + b" ", now=NOW)


def test_wrong_secret_is_rejected():
    ts, sig = signed(secret="other")
    with pytest.raises(InvalidSignatureError):
        verify_signature(SECRET, ts, sig, BODY, now=NOW)


def test_tampered_timestamp_is_rejected():
    _, sig = signed()
    with pytest.raises(InvalidSignatureError):
        verify_signature(SECRET, str(NOW + 1), sig, BODY, now=NOW)


def test_old_message_is_rejected_as_replay():
    ts, sig = signed(timestamp=NOW - 301)
    with pytest.raises(InvalidSignatureError, match="window"):
        verify_signature(SECRET, ts, sig, BODY, now=NOW)


def test_message_from_the_future_is_rejected():
    ts, sig = signed(timestamp=NOW + 301)
    with pytest.raises(InvalidSignatureError, match="window"):
        verify_signature(SECRET, ts, sig, BODY, now=NOW)


def test_message_at_window_edge_is_accepted():
    ts, sig = signed(timestamp=NOW - 300)
    verify_signature(SECRET, ts, sig, BODY, now=NOW)


def test_non_numeric_timestamp_is_rejected():
    with pytest.raises(InvalidSignatureError, match="timestamp"):
        verify_signature(SECRET, "yesterday", "sha256=abc", BODY, now=NOW)


def test_signature_without_prefix_is_rejected():
    ts, sig = signed()
    with pytest.raises(InvalidSignatureError):
        verify_signature(SECRET, ts, sig.removeprefix("sha256="), BODY, now=NOW)
