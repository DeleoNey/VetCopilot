# ДЗ 3: тести SQLAlchemy-моделей (структура, обмеження, зв'язки)
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, InvalidRequestError
from sqlalchemy.orm import selectinload

from app.db.base import Base
from app.models import Owner, Pet, Symptom, Visit, visit_symptoms


def test_all_tables_are_registered_in_metadata():
    """Якщо забув імпортувати модель у app/models/__init__.py — Alembic її не побачить."""
    assert set(Base.metadata.tables) == {
        "ai_jobs",
        "users",
        "owners",
        "pets",
        "symptoms",
        "visits",
        "visit_symptoms",
    }


async def test_owner_defaults(session):
    owner = Owner(name="Ivan", phone="+380671234567")
    session.add(owner)
    await session.flush()
    await session.refresh(owner)

    assert owner.id is not None
    assert owner.subscription_active is True
    assert owner.created_at is not None


async def test_owner_phone_must_be_unique(session):
    session.add(Owner(name="A", phone="+380671234567"))
    session.add(Owner(name="B", phone="+380671234567"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_symptom_name_must_be_unique(session):
    session.add(Symptom(name="cough"))
    session.add(Symptom(name="cough"))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_pet_requires_existing_owner(session):
    session.add(Pet(name="Rex", species="dog", owner_id=999))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_cannot_delete_owner_who_has_pets(session, make_owner, make_pet):
    """ondelete=RESTRICT: медичні дані не зникають каскадом."""
    owner = await make_owner()
    await make_pet(owner)
    with pytest.raises(IntegrityError):
        await session.execute(delete(Owner).where(Owner.id == owner.id))


async def test_visit_symptoms_many_to_many_roundtrip(
    session, make_owner, make_pet, make_vet, make_visit
):
    pet = await make_pet(await make_owner())
    vet = await make_vet()
    visit = await make_visit(pet, vet, symptoms=("cough", "fever"))
    await session.commit()
    session.expunge_all()  # скинути identity map — читаємо «з нуля» з БД

    loaded = (
        await session.execute(
            select(Visit).where(Visit.id == visit.id).options(selectinload(Visit.symptoms))
        )
    ).scalar_one()
    assert sorted(s.name for s in loaded.symptoms) == ["cough", "fever"]

    # зворотний бік зв'язку (back_populates)
    cough = (
        await session.execute(
            select(Symptom).where(Symptom.name == "cough").options(selectinload(Symptom.visits))
        )
    ).scalar_one()
    assert [v.id for v in cough.visits] == [visit.id]


async def test_deleting_visit_removes_links_but_keeps_symptoms(
    session, make_owner, make_pet, make_vet, make_visit
):
    """ondelete=CASCADE на visit_symptoms.visit_id; довідник symptoms не чіпаємо."""
    pet = await make_pet(await make_owner())
    visit = await make_visit(pet, await make_vet(), symptoms=("cough", "fever"))
    await session.commit()
    session.expunge_all()

    await session.execute(delete(Visit).where(Visit.id == visit.id))
    await session.commit()

    links = (await session.execute(select(func.count()).select_from(visit_symptoms))).scalar_one()
    symptoms = (await session.execute(select(func.count()).select_from(Symptom))).scalar_one()
    assert links == 0
    assert symptoms == 2


async def test_relationships_are_not_lazy_loaded(session, make_owner, make_pet):
    """lazy='raise': замість прихованого запиту (і MissingGreenlet в async) — зрозуміла помилка."""
    pet = await make_pet(await make_owner())
    await session.commit()
    session.expunge_all()

    pet = (await session.execute(select(Pet))).scalar_one()
    with pytest.raises(InvalidRequestError):
        _ = pet.owner
