# ДЗ 5: реєстрація, логін (JWT) і захист POST /visits
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import create_access_token, verify_password
from app.models import User, Visit

REGISTER = "/api/v1/auth/register"
TOKEN = "/api/v1/auth/token"
VISITS = "/api/v1/visits"


def user_payload(**overrides):
    return {
        "name": "Dr. House",
        "email": "house@example.com",
        "password": "supersecret1",
    } | overrides


async def login(client, email: str, password: str):
    # OAuth2-форма: поля називаються username/password, у нас username = email
    return await client.post(TOKEN, data={"username": email, "password": password})


def visit_payload(pet_id: int):
    return {
        "pet_id": pet_id,
        "symptoms": ["cough"],
        "visit_date": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
    }


# ---------- POST /auth/register ----------


async def test_register_returns_201_without_secrets(anon_client):
    response = await anon_client.post(REGISTER, json=user_payload())

    assert response.status_code == 201
    body = response.json()
    assert body == {"id": 1, "name": "Dr. House", "email": "house@example.com", "is_active": True}


async def test_register_stores_only_a_password_hash(anon_client, db):
    await anon_client.post(REGISTER, json=user_payload())

    user = (await db.execute(select(User))).scalar_one()
    assert user.hashed_password != "supersecret1"
    assert user.hashed_password.startswith("$argon2")
    assert verify_password("supersecret1", user.hashed_password)


async def test_register_duplicate_email_returns_409_ignoring_case(anon_client):
    await anon_client.post(REGISTER, json=user_payload())

    response = await anon_client.post(REGISTER, json=user_payload(email="HOUSE@example.com"))

    assert response.status_code == 409
    assert response.json() == {"detail": "User with this email already exists"}


async def test_register_normalizes_email_to_lowercase(anon_client):
    response = await anon_client.post(REGISTER, json=user_payload(email="House@Example.com"))
    assert response.json()["email"] == "house@example.com"


async def test_register_rejects_invalid_data(anon_client):
    assert (
        await anon_client.post(REGISTER, json=user_payload(password="short"))
    ).status_code == 422
    assert (
        await anon_client.post(REGISTER, json=user_payload(email="not-an-email"))
    ).status_code == 422
    assert (await anon_client.post(REGISTER, json=user_payload(is_active=False))).status_code == 422


# ---------- POST /auth/token ----------


async def test_login_returns_bearer_token_with_user_id_and_expiry(anon_client, vet):
    response = await login(anon_client, "vet@example.com", "secret123")

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    payload = jwt.decode(
        body["access_token"], settings.secret_key, algorithms=[settings.jwt_algorithm]
    )
    assert payload["sub"] == str(vet.id)
    lifetime = datetime.fromtimestamp(payload["exp"], UTC) - datetime.now(UTC)
    assert timedelta(minutes=29) < lifetime <= timedelta(minutes=30)  # BR-33


async def test_login_email_is_case_insensitive(anon_client, vet):
    response = await login(anon_client, "VET@Example.com", "secret123")
    assert response.status_code == 200


async def test_login_wrong_password_and_unknown_email_look_identical(anon_client, vet):
    """Не підказуємо, чи існує такий email."""
    wrong_password = await login(anon_client, "vet@example.com", "wrong-password")
    unknown_email = await login(anon_client, "nobody@example.com", "secret123")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert (
        wrong_password.json() == unknown_email.json() == {"detail": "Incorrect email or password"}
    )
    assert wrong_password.headers["www-authenticate"] == "Bearer"


async def test_login_for_user_without_password_returns_401(anon_client, db):
    db.add(User(name="Legacy", email="legacy@example.com", hashed_password=None))
    await db.commit()

    response = await login(anon_client, "legacy@example.com", "anything123")

    assert response.status_code == 401


async def test_login_inactive_user_returns_403(anon_client, vet, db):
    vet.is_active = False
    await db.commit()

    response = await login(anon_client, "vet@example.com", "secret123")

    assert response.status_code == 403
    assert response.json() == {"detail": "Inactive user"}


# ---------- захист POST /visits ----------


async def test_registered_vet_can_create_visit_under_own_name(anon_client, pet):
    """Наскрізний сценарій: register -> token -> POST /visits; vet_name береться з токена."""
    await anon_client.post(REGISTER, json=user_payload())
    token = (await login(anon_client, "house@example.com", "supersecret1")).json()["access_token"]

    response = await anon_client.post(
        VISITS, json=visit_payload(pet.id), headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 201
    assert response.json()["vet_name"] == "Dr. House"


async def test_create_visit_without_token_returns_401_and_saves_nothing(anon_client, pet, db):
    response = await anon_client.post(VISITS, json=visit_payload(pet.id))

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    count = (await db.execute(select(func.count()).select_from(Visit))).scalar_one()
    assert count == 0


async def test_create_visit_with_garbage_token_returns_401(anon_client, pet):
    response = await anon_client.post(
        VISITS, json=visit_payload(pet.id), headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Could not validate credentials"}


async def test_create_visit_with_expired_token_returns_401(anon_client, pet, vet):
    token = create_access_token(vet.id, expires_delta=timedelta(seconds=-1))
    response = await anon_client.post(
        VISITS, json=visit_payload(pet.id), headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401


async def test_create_visit_with_token_signed_by_another_key_returns_401(anon_client, pet, vet):
    forged = jwt.encode(
        {"sub": str(vet.id), "exp": datetime.now(UTC) + timedelta(minutes=5)},
        "another-secret-key-0123456789-abcdef",
        algorithm="HS256",
    )
    response = await anon_client.post(
        VISITS, json=visit_payload(pet.id), headers={"Authorization": f"Bearer {forged}"}
    )
    assert response.status_code == 401


async def test_create_visit_with_unsigned_alg_none_token_returns_401(anon_client, pet, vet):
    """Класична атака: токен без підпису. decode() має приймати лише явно дозволені алгоритми."""
    unsigned = jwt.encode(
        {"sub": str(vet.id), "exp": datetime.now(UTC) + timedelta(minutes=5)},
        None,
        algorithm="none",
    )
    response = await anon_client.post(
        VISITS, json=visit_payload(pet.id), headers={"Authorization": f"Bearer {unsigned}"}
    )
    assert response.status_code == 401


async def test_create_visit_with_token_of_deleted_user_returns_401(anon_client, pet):
    token = create_access_token(user_id=999)
    response = await anon_client.post(
        VISITS, json=visit_payload(pet.id), headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401


async def test_create_visit_by_deactivated_vet_returns_403(client, pet, vet, db):
    vet.is_active = False
    await db.commit()

    response = await client.post(VISITS, json=visit_payload(pet.id))

    assert response.status_code == 403
    assert response.json() == {"detail": "Inactive user"}


async def test_reading_visits_does_not_require_a_token(anon_client, vet):
    assert (await anon_client.get(VISITS)).status_code == 200
    assert (await anon_client.get(f"{VISITS}/1")).status_code == 404  # 404, а не 401
