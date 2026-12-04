# Фікстури для тестів БД (ДЗ 3): in-memory SQLite + «фабрики» тестових даних.
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

import app.models  # noqa: F401  (реєструє всі моделі в Base.metadata)
from app.core.config import settings
from app.db.base import Base
from app.db.session import make_engine
from app.models import Owner, Pet, Symptom, User, Visit


@pytest.fixture
async def engine():
    engine = make_engine("sqlite+aiosqlite:///:memory:", echo=settings.echo_sql)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def session(engine):
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session


@pytest.fixture
def make_vet(session):
    async def _make(name: str = "Dr. Test", email: str = "vet@example.com") -> User:
        vet = User(name=name, email=email)
        session.add(vet)
        await session.flush()
        return vet

    return _make


@pytest.fixture
def make_owner(session):
    counter = iter(range(1, 10_000))

    async def _make(name: str = "Ivan", subscription_active: bool = True) -> Owner:
        owner = Owner(
            name=name,
            phone=f"+38067{next(counter):07d}",
            subscription_active=subscription_active,
        )
        session.add(owner)
        await session.flush()
        return owner

    return _make


@pytest.fixture
def make_pet(session):
    async def _make(owner: Owner, name: str = "Rex", species: str = "dog") -> Pet:
        pet = Pet(name=name, species=species, owner_id=owner.id)
        session.add(pet)
        await session.flush()
        return pet

    return _make


@pytest.fixture
def make_visit(session):
    symptoms_cache: dict[str, Symptom] = {}

    async def _make(
        pet: Pet,
        vet: User,
        days_ago: int = 1,
        symptoms: tuple[str, ...] = ("cough",),
        notes: str | None = None,
    ) -> Visit:
        objs = []
        for name in symptoms:
            if name not in symptoms_cache:
                symptoms_cache[name] = Symptom(name=name)
                session.add(symptoms_cache[name])
            objs.append(symptoms_cache[name])
        visit = Visit(
            pet_id=pet.id,
            vet_id=vet.id,
            visit_date=datetime.now(UTC) - timedelta(days=days_ago),
            notes=notes,
            symptoms=objs,
        )
        session.add(visit)
        await session.flush()
        return visit

    return _make
