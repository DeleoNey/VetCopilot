# ДЗ 5: request_id у відповіді та в логах усіх шарів
import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta


async def test_every_response_has_request_id_header(anon_client):
    response = await anon_client.get("/")
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_each_request_gets_its_own_id(anon_client):
    first = await anon_client.get("/")
    second = await anon_client.get("/")
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]


async def test_client_supplied_request_id_is_echoed(anon_client):
    response = await anon_client.get("/", headers={"X-Request-ID": "trace-abc.123"})
    assert response.headers["X-Request-ID"] == "trace-abc.123"


async def test_unsafe_request_id_is_replaced(anon_client):
    """Захист від log injection: пробіли, ';' та надто довгі значення не приймаємо."""
    for bad in ("has space", "semi;colon", "x" * 65):
        response = await anon_client.get("/", headers={"X-Request-ID": bad})
        assert response.headers["X-Request-ID"] != bad
        assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])


async def test_access_log_contains_request_details(anon_client, caplog):
    caplog.set_level(logging.INFO)

    await anon_client.get("/", headers={"X-Request-ID": "test-123"})

    records = [r for r in caplog.records if r.name == "app.access"]
    assert len(records) == 1
    record = records[0]
    assert record.request_id == "test-123"
    assert record.method == "GET"
    assert record.path == "/"
    assert record.status_code == 200
    assert record.duration_ms >= 0


async def test_service_logs_carry_the_same_request_id(client, pet, caplog):
    """Сервіс нічого не знає про HTTP, а його лог має request_id (через ContextVar)."""
    caplog.set_level(logging.INFO)
    payload = {
        "pet_id": pet.id,
        "symptoms": ["cough"],
        "visit_date": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
    }

    response = await client.post(
        "/api/v1/visits", json=payload, headers={"X-Request-ID": "create-visit-1"}
    )

    assert response.status_code == 201
    created = [r for r in caplog.records if r.name == "app.services.visit_service"]
    assert len(created) == 1
    assert created[0].getMessage() == "visit created"
    assert created[0].visit_id == response.json()["id"]
    assert created[0].request_id == "create-visit-1"


async def test_request_ids_do_not_leak_between_concurrent_requests(anon_client, caplog):
    caplog.set_level(logging.INFO)

    await asyncio.gather(
        *(
            anon_client.get(f"/api/v1/visits/{i}", headers={"X-Request-ID": f"req-{i}"})
            for i in range(1, 11)
        )
    )

    records = [r for r in caplog.records if r.name == "app.access"]
    assert len(records) == 10
    for record in records:
        assert record.request_id == f"req-{record.path.rsplit('/', 1)[1]}"
