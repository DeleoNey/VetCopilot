# Інтеграційні тести API: реальні Router -> Service -> Repository -> SQLite (in-memory).
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

import app.models
from app.api.dependencies import get_db
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import make_engine
from app.main import app
from app.models import Owner, Pet, User

# argon2 навмисно повільний, тому хеш рахуємо один раз на весь запуск тестів
VET_PASSWORD = "secret123"
_VET_PASSWORD_HASH = hash_password(VET_PASSWORD)


@pytest.fixture
async def engine():
    engine = make_engine("sqlite+aiosqlite:///:memory:", echo=settings.echo_sql)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
def session_factory(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def override_db(session_factory):
    """Підміняє залежність get_db: кожен запит отримує сесію до ТЕСТОВОЇ БД."""

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()


@pytest.fixture
async def anon_client(override_db):
    """Клієнт БЕЗ токена."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", follow_redirects=True
    ) as ac:
        yield ac


@pytest.fixture
async def db(session_factory):
    """Окрема сесія для підготовки даних і перевірки стану БД після запитів."""
    async with session_factory() as session:
        yield session


@pytest.fixture
async def vet(db):
    """Ветеринар з id=1, email vet@example.com, пароль secret123."""
    vet = User(name="Dr. Test", email="vet@example.com", hashed_password=_VET_PASSWORD_HASH)
    db.add(vet)
    await db.commit()
    assert vet.id == 1
    return vet


@pytest.fixture
async def client(override_db, vet):
    """Клієнт, який уже автентифікований як ветеринар `vet` (заголовок Authorization)."""
    headers = {"Authorization": f"Bearer {create_access_token(vet.id)}"}
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        follow_redirects=True,
        headers=headers,
    ) as ac:
        yield ac


@pytest.fixture
async def pet(db, vet):
    owner = Owner(name="Ivan", phone="+380671111111", subscription_active=True)
    db.add(owner)
    await db.flush()
    pet = Pet(name="Rex", species="dog", owner_id=owner.id)
    db.add(pet)
    await db.commit()
    return pet


@pytest.fixture
async def expired_pet(db, vet):
    """Тварина власника з простроченою підпискою."""
    owner = Owner(name="Petro", phone="+380672222222", subscription_active=False)
    db.add(owner)
    await db.flush()
    pet = Pet(name="Tom", species="cat", owner_id=owner.id)
    db.add(pet)
    await db.commit()
    return pet


@pytest.fixture(autouse=True)
def generous_usage_limits():
    from app.api.dependencies import get_usage_limiter
    from app.core.usage_limits import UsageLimiter

    limiter = UsageLimiter(rate_per_minute=10_000, daily_token_quota=10_000_000)
    app.dependency_overrides[get_usage_limiter] = lambda: limiter
    yield limiter
    app.dependency_overrides.pop(get_usage_limiter, None)
