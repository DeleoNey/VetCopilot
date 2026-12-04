# ДЗ 5: хешування паролів і JWT
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.exceptions import InvalidCredentialsError
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_hash_is_not_plain_text_and_verifies():
    hashed = hash_password("secret123")
    assert hashed != "secret123"
    assert verify_password("secret123", hashed) is True


def test_wrong_password_does_not_verify():
    assert verify_password("wrong", hash_password("secret123")) is False


def test_same_password_gives_different_hashes_because_of_salt():
    assert hash_password("secret123") != hash_password("secret123")


def test_token_roundtrip_returns_user_id():
    assert decode_access_token(create_access_token(42)) == 42


def test_expired_token_is_rejected():
    token = create_access_token(1, expires_delta=timedelta(seconds=-1))
    with pytest.raises(InvalidCredentialsError):
        decode_access_token(token)


def test_tampered_token_is_rejected():
    token = create_access_token(1)
    tampered = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
    with pytest.raises(InvalidCredentialsError):
        decode_access_token(tampered)


def test_token_signed_with_another_key_is_rejected():
    forged = jwt.encode(
        {"sub": "1", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "another-secret-key-0123456789-abcdef",
        algorithm="HS256",
    )
    with pytest.raises(InvalidCredentialsError):
        decode_access_token(forged)


@pytest.mark.parametrize(
    "payload",
    [
        {"exp": datetime.now(UTC) + timedelta(minutes=5)},  # немає sub
        {"sub": "1"},  # немає exp: токен «вічний»
        {"sub": "not-a-number", "exp": datetime.now(UTC) + timedelta(minutes=5)},
    ],
    ids=["no-sub", "no-exp", "non-numeric-sub"],
)
def test_token_with_bad_payload_is_rejected(payload):
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    with pytest.raises(InvalidCredentialsError):
        decode_access_token(token)


def test_garbage_is_rejected():
    with pytest.raises(InvalidCredentialsError):
        decode_access_token("definitely-not-a-jwt")
