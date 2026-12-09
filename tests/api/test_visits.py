# ДЗ 4: інтеграційні тести /api/v1/visits (Router -> Service -> Repository -> БД)
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.main import app
from app.models import Pet, Symptom, Visit
from app.repositories.visit_repo import VisitRepository

BASE = "/api/v1/visits"


def make_payload(pet_id: int, **overrides):
    data = {
        "pet_id": pet_id,
        "symptoms": ["Cough"],
        "visit_date": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        "notes": "first visit",
    }
    return data | overrides


async def create_visit(client, pet_id: int, **overrides):
    response = await client.post(BASE, json=make_payload(pet_id, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


async def count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


# ---------- POST ----------


async def test_create_visit_returns_201_and_visit_out(client, pet, vet):
    response = await client.post(BASE, json=make_payload(pet.id))

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 1
    assert body["pet_id"] == pet.id
    assert body["vet_name"] == vet.name  # ветеринар береться з get_current_vet, не від клієнта
    assert body["symptoms"] == ["cough"]  # нормалізовано схемою
    assert body["notes"] == "first visit"
    assert "created_at" in body  # згенерований БД, тому сервіс перечитує візит після commit
    assert "visit_date" in body


async def test_create_visit_for_unknown_pet_returns_404(client, vet):
    """BR-1."""
    response = await client.post(BASE, json=make_payload(999))
    assert response.status_code == 404
    assert response.json() == {"detail": "Pet not found"}


async def test_create_visit_with_expired_subscription_returns_403(client, expired_pet, db):
    """BR-2: підписка власника прострочена."""
    response = await client.post(BASE, json=make_payload(expired_pet.id))

    assert response.status_code == 403
    assert response.json() == {"detail": "Owner subscription is not active"}
    # і нічого не збереглось
    assert await count(db, Visit) == 0
    assert await count(db, Symptom) == 0


async def test_symptoms_are_reused_between_visits(client, pet, db):
    """BR-5: довідник симптомів без дублікатів."""
    await create_visit(client, pet.id, symptoms=["Cough"])
    await create_visit(client, pet.id, symptoms=["cough", "fever"])

    names = (await db.execute(select(Symptom.name).order_by(Symptom.name))).scalars().all()
    assert list(names) == ["cough", "fever"]


async def test_create_visit_is_atomic_when_something_fails(client, pet, db, monkeypatch):
    """BR-13: якщо падає створення візиту, нові симптоми теж не зберігаються."""

    async def boom(self, *args, **kwargs):
        raise RuntimeError("database exploded")

    monkeypatch.setattr(VisitRepository, "add", boom)
    # raise_app_exceptions=False: замість винятку в тесті отримуємо відповідь 500
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(
        transport=transport, base_url="http://test", headers=client.headers
    ) as failing_client:
        response = await failing_client.post(BASE, json=make_payload(pet.id, symptoms=["rash"]))

    assert response.status_code == 500
    assert await count(db, Visit) == 0
    assert await count(db, Symptom) == 0


@pytest.mark.parametrize(
    "overrides",
    [
        {"visit_date": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
        {"symptoms": []},
        {"vet_id": 5},
    ],
    ids=["future-date", "no-symptoms", "extra-field"],
)
async def test_create_visit_with_invalid_body_returns_422(client, pet, overrides):
    response = await client.post(BASE, json=make_payload(pet.id, **overrides))
    assert response.status_code == 422


# ---------- GET one ----------


async def test_get_visit_returns_200(client, pet):
    created = await create_visit(client, pet.id)

    response = await client.get(f"{BASE}/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created


async def test_get_missing_visit_returns_404(client, vet):
    response = await client.get(f"{BASE}/999")
    assert response.status_code == 404
    assert response.json() == {"detail": "Visit not found"}


async def test_get_visit_with_invalid_id_returns_422(client, vet):
    assert (await client.get(f"{BASE}/0")).status_code == 422
    assert (await client.get(f"{BASE}/abc")).status_code == 422


# ---------- GET list (cursor-пагінація) ----------


async def collect_pages(client, limit: int, **params) -> list[list[int]]:
    """Іде за next_cursor до кінця і повертає id візитів по сторінках."""
    pages, cursor = [], None
    while True:
        query = {"limit": limit, **params}
        if cursor:
            query["cursor"] = cursor
        body = (await client.get(BASE, params=query)).json()
        pages.append([v["id"] for v in body["items"]])
        cursor = body["next_cursor"]
        if cursor is None:
            return pages
        assert len(pages) < 20, "next_cursor ніколи не закінчується"


async def test_list_visits_empty(client):
    response = await client.get(BASE)
    assert response.status_code == 200
    assert response.json() == {"items": [], "limit": 10, "next_cursor": None}


async def test_list_visits_walks_all_pages_newest_first(client, pet):
    now = datetime.now(UTC)
    for days_ago in (5, 4, 3, 2, 1):  # id 1..5, найновіший — id 5
        await create_visit(client, pet.id, visit_date=(now - timedelta(days=days_ago)).isoformat())

    pages = await collect_pages(client, limit=2)

    assert pages == [[5, 4], [3, 2], [1]]


async def test_no_empty_last_page_when_count_is_multiple_of_limit(client, pet):
    for _ in range(4):
        await create_visit(client, pet.id)

    pages = await collect_pages(client, limit=2)

    assert [len(p) for p in pages] == [2, 2]  # без зайвої порожньої третьої сторінки


async def test_first_page_has_cursor_only_if_more_items_exist(client, pet):
    await create_visit(client, pet.id)
    body = (await client.get(BASE, params={"limit": 1})).json()
    assert body["next_cursor"] is None


async def test_pagination_is_stable_when_new_visit_appears_between_pages(client, pet):
    """Головна перевага cursor над offset: нові записи не зсувають наступні сторінки."""
    now = datetime.now(UTC)
    for days_ago in (3, 2, 1):  # id 1, 2, 3
        await create_visit(client, pet.id, visit_date=(now - timedelta(days=days_ago)).isoformat())

    first = (await client.get(BASE, params={"limit": 2})).json()
    assert [v["id"] for v in first["items"]] == [3, 2]

    # поки клієнт «гортає», з'являється найновіший візит
    await create_visit(client, pet.id, visit_date=(now - timedelta(hours=1)).isoformat())

    second = (await client.get(BASE, params={"limit": 2, "cursor": first["next_cursor"]})).json()
    assert [v["id"] for v in second["items"]] == [1]  # без дублікатів і пропусків


async def test_pagination_with_identical_visit_dates(client, pet):
    """Однакова дата в усіх візитів: порядок і курсор тримаються на id."""
    same_date = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    for _ in range(3):
        await create_visit(client, pet.id, visit_date=same_date)

    pages = await collect_pages(client, limit=1)

    assert pages == [[3], [2], [1]]


async def test_list_visits_items_contain_vet_and_symptoms(client, pet, vet):
    """Серіалізація списку потребує завантажених зв'язків (selectinload/joinedload у repo)."""
    await create_visit(client, pet.id, symptoms=["cough", "fever"])

    item = (await client.get(BASE)).json()["items"][0]

    assert item["vet_name"] == vet.name
    assert sorted(item["symptoms"]) == ["cough", "fever"]


async def test_list_visits_filter_by_pet_id_works_with_cursor(client, pet, db):
    other = Pet(name="Tom", species="cat", owner_id=pet.owner_id)
    db.add(other)
    await db.commit()
    await create_visit(client, pet.id)
    for _ in range(3):
        await create_visit(client, other.id)

    pages = await collect_pages(client, limit=2, pet_id=other.id)

    assert [len(p) for p in pages] == [2, 1]
    assert sorted(i for page in pages for i in page) == [2, 3, 4]


async def test_list_visits_invalid_cursor_returns_400(client):
    response = await client.get(BASE, params={"cursor": "garbage"})
    assert response.status_code == 400
    assert response.json() == {"detail": "Invalid cursor"}


async def test_list_visits_invalid_limit_returns_422(client):
    assert (await client.get(BASE, params={"limit": 0})).status_code == 422
    assert (await client.get(BASE, params={"limit": 101})).status_code == 422


# ---------- PATCH ----------


async def test_patch_updates_only_sent_fields(client, pet):
    created = await create_visit(client, pet.id)

    response = await client.patch(f"{BASE}/{created['id']}", json={"notes": "updated"})

    assert response.status_code == 200
    body = response.json()
    assert body["notes"] == "updated"
    assert body["symptoms"] == created["symptoms"]
    assert body["visit_date"] == created["visit_date"]
    assert body["pet_id"] == created["pet_id"]


async def test_patch_replaces_symptoms_and_keeps_dictionary(client, pet, db):
    """BR-9: список симптомів замінюється повністю; старий симптом лишається в довіднику."""
    created = await create_visit(client, pet.id, symptoms=["cough"])

    response = await client.patch(
        f"{BASE}/{created['id']}", json={"symptoms": ["  Fever ", "fever", "Rash"]}
    )

    assert response.status_code == 200
    assert sorted(response.json()["symptoms"]) == ["fever", "rash"]
    names = (await db.execute(select(Symptom.name))).scalars().all()
    assert sorted(names) == ["cough", "fever", "rash"]


async def test_patch_null_notes_clears_notes(client, pet):
    created = await create_visit(client, pet.id)

    response = await client.patch(f"{BASE}/{created['id']}", json={"notes": None})

    assert response.status_code == 200
    assert response.json()["notes"] is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"visit_date": None},
        {"symptoms": None},
        {"pet_id": 2},
        {"visit_date": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    ],
    ids=["empty-body", "null-date", "null-symptoms", "pet_id-not-editable", "future-date"],
)
async def test_patch_with_invalid_body_returns_422(client, pet, body):
    created = await create_visit(client, pet.id)
    response = await client.patch(f"{BASE}/{created['id']}", json=body)
    assert response.status_code == 422


async def test_patch_missing_visit_returns_404(client, vet):
    response = await client.patch(f"{BASE}/999", json={"notes": "x"})
    assert response.status_code == 404
    assert response.json() == {"detail": "Visit not found"}


# ---------- DELETE ----------


async def test_delete_returns_204_and_removes_visit_but_keeps_symptoms(client, pet, db):
    """BR-10."""
    created = await create_visit(client, pet.id, symptoms=["cough", "fever"])

    response = await client.delete(f"{BASE}/{created['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert (await client.get(f"{BASE}/{created['id']}")).status_code == 404
    assert await count(db, Visit) == 0
    assert await count(db, Symptom) == 2


async def test_delete_does_not_touch_other_visits(client, pet):
    first = await create_visit(client, pet.id, symptoms=["cough"])
    second = await create_visit(client, pet.id, symptoms=["cough"])

    await client.delete(f"{BASE}/{first['id']}")

    response = await client.get(f"{BASE}/{second['id']}")
    assert response.status_code == 200
    assert response.json()["symptoms"] == ["cough"]


async def test_delete_missing_visit_returns_404(client, vet):
    response = await client.delete(f"{BASE}/999")
    assert response.status_code == 404


@pytest.fixture
def published():
    from app.api.dependencies import get_event_publisher
    from app.events.publisher import InMemoryEventPublisher

    publisher = InMemoryEventPublisher()
    app.dependency_overrides[get_event_publisher] = lambda: publisher
    return publisher


async def test_create_visit_publishes_visit_created_event(client, pet, vet, published):
    created = await create_visit(client, pet.id)

    [event] = published.events
    assert event.type == "visit.created"
    assert event.detail["visit_id"] == created["id"]
    assert event.detail["pet_id"] == pet.id
    assert event.detail["vet_id"] == vet.id
    assert event.detail["request_id"] != "-"


async def test_failed_visit_creation_publishes_nothing(client, expired_pet, published):
    response = await client.post(BASE, json=make_payload(expired_pet.id))

    assert response.status_code == 403
    assert published.events == []


async def test_event_publisher_outage_does_not_fail_visit_creation(client, pet, vet):
    from app.api.dependencies import get_event_publisher

    class Broken:
        async def publish(self, event_type, detail):
            raise ConnectionError("eventbridge down")

    app.dependency_overrides[get_event_publisher] = lambda: Broken()

    response = await client.post(BASE, json=make_payload(pet.id))

    assert response.status_code == 201
