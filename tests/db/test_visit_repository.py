# ДЗ 3: VisitRepository.list_for_pet_since — фільтр за датою і відсутність N+1
from contextlib import contextmanager

from sqlalchemy import event

from app.repositories.visit_repo import VisitRepository


@contextmanager
def count_queries(engine):
    """Рахує кожен SQL-запит, що реально відправляється в БД."""
    statements: list[str] = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", before_cursor_execute)
    try:
        yield statements
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", before_cursor_execute)


async def test_returns_only_visits_of_the_pet_within_90_days(
    session, make_owner, make_pet, make_vet, make_visit
):
    owner = await make_owner()
    rex = await make_pet(owner, name="Rex")
    tom = await make_pet(owner, name="Tom", species="cat")
    vet = await make_vet()
    v1 = await make_visit(rex, vet, days_ago=1)
    v30 = await make_visit(rex, vet, days_ago=30)
    v89 = await make_visit(rex, vet, days_ago=89)
    await make_visit(rex, vet, days_ago=100)  # занадто давно
    await make_visit(tom, vet, days_ago=1)  # інша тварина
    await session.commit()
    session.expunge_all()

    visits = await VisitRepository(session).list_for_pet_since(rex.id)

    assert [v.id for v in visits] == [v1.id, v30.id, v89.id]  # і одразу: найновіші першими


async def test_days_parameter_changes_the_period(
    session, make_owner, make_pet, make_vet, make_visit
):
    pet = await make_pet(await make_owner())
    vet = await make_vet()
    recent = await make_visit(pet, vet, days_ago=2)
    await make_visit(pet, vet, days_ago=20)
    await session.commit()
    session.expunge_all()

    visits = await VisitRepository(session).list_for_pet_since(pet.id, days=7)

    assert [v.id for v in visits] == [recent.id]


async def test_unknown_pet_returns_empty_list(session):
    assert await VisitRepository(session).list_for_pet_since(999) == []


async def test_symptoms_and_vet_are_already_loaded(
    session, make_owner, make_pet, make_vet, make_visit
):
    """Зв'язки lazy='raise': якщо repo не підвантажив їх — тут буде помилка."""
    pet = await make_pet(await make_owner())
    vet = await make_vet(name="Dr. House", email="house@example.com")
    await make_visit(pet, vet, symptoms=("cough", "fever"))
    await session.commit()
    session.expunge_all()

    visit = (await VisitRepository(session).list_for_pet_since(pet.id))[0]

    assert visit.vet.name == "Dr. House"
    assert sorted(s.name for s in visit.symptoms) == ["cough", "fever"]


async def test_no_n_plus_one(session, engine, make_owner, make_pet, make_vet, make_visit):
    """10 візитів по 3 симптоми: має бути не більше 2 запитів, а не 1 + 10 + 10."""
    pet = await make_pet(await make_owner())
    vet = await make_vet()
    for day in range(1, 11):
        await make_visit(pet, vet, days_ago=day, symptoms=("cough", "fever", "rash"))
    await session.commit()
    session.expunge_all()

    repo = VisitRepository(session)
    with count_queries(engine) as statements:
        visits = await repo.list_for_pet_since(pet.id)
        for visit in visits:  # торкаємось усього, що віддамо клієнту
            _ = visit.vet.name
            _ = [s.name for s in visit.symptoms]

    assert len(visits) == 10
    assert len(statements) <= 2, statements
