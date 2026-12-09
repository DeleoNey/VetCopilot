import json
import uuid
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.ai.intake import IntakeService
from app.ai.llm.base import LLMError
from app.ai.llm.fake import FakeLLM
from app.api.dependencies import (
    get_checkpointer,
    get_intake_service,
    get_llm_client,
    get_search_service,
)
from app.core.security import create_access_token
from app.main import app
from app.models import Symptom, User, Visit
from app.rag.chunking import load_corpus
from app.rag.embeddings import EmbeddingError, HashingEmbedder
from app.rag.ingest import ingest_documents
from app.rag.retriever import Retriever
from app.rag.store import InMemoryChunkStore
from app.services.search_service import SearchService

URL = "/api/v1/ai/triage"
CORPUS = Path(__file__).resolve().parents[2] / "corpus"


def draft(**overrides) -> str:
    data = {
        "pet_name": "Rex",
        "species": "dog",
        "symptoms": ["vomiting"],
        "duration_days": 1,
        "severity_hint": "mild",
        "red_flags": [],
    }
    return json.dumps(data | overrides)


def assessment(**overrides) -> str:
    data = {
        "level": "routine",
        "reasons": ["Mild signs for one day."],
        "citations": [1],
        "confidence": 0.9,
    }
    return json.dumps(data | overrides)


@pytest.fixture
async def install(override_db):
    saver = InMemorySaver()
    embedder = HashingEmbedder()
    store = InMemoryChunkStore()
    await ingest_documents(load_corpus(CORPUS), embedder, store)
    search = SearchService(Retriever(embedder, store))

    def setup(intake_replies, assess_replies):
        intake_llm = FakeLLM(intake_replies)
        assess_llm = FakeLLM(assess_replies)
        intake = IntakeService(intake_llm, cache_size=0)
        app.dependency_overrides[get_checkpointer] = lambda: saver
        app.dependency_overrides[get_search_service] = lambda: search
        app.dependency_overrides[get_intake_service] = lambda: intake
        app.dependency_overrides[get_llm_client] = lambda: assess_llm
        return assess_llm

    return setup


async def test_routine_case_completes_immediately(client, install):
    install([draft()], [assessment()])

    response = await client.post(URL, json={"text": "Rex vomited once"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["pending"] is None
    assert body["result"]["level"] == "routine"
    assert body["result"]["citations"][0]["doc_id"] == "vomiting-in-dogs"
    uuid.UUID(body["triage_id"])


async def test_urgent_case_waits_for_review(client, install):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])

    body = (await client.post(URL, json={"text": "Rex had a seizure"})).json()

    assert body["status"] == "awaiting_review"
    assert body["result"] is None
    assert body["pending"]["level"] == "urgent"
    assert body["pending"]["red_flags"] == ["seizure"]


async def test_review_completes_triage_with_override_and_note(client, install):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]

    response = await client.post(
        f"{URL}/{triage_id}/review", json={"level": "soon", "note": "Seizure was brief"}
    )

    assert response.status_code == 200
    result = response.json()["result"]
    assert result["level"] == "soon"
    assert result["reviewed"] is True
    assert result["reviewer_note"] == "Seizure was brief"


async def test_review_without_changes_confirms_assessment(client, install):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]

    result = (await client.post(f"{URL}/{triage_id}/review", json={})).json()["result"]

    assert result["level"] == "urgent"
    assert result["reviewed"] is True


async def test_review_of_completed_triage_is_409(client, install):
    install([draft()], [assessment()])
    triage_id = (await client.post(URL, json={"text": "Rex vomited once"})).json()["triage_id"]

    response = await client.post(f"{URL}/{triage_id}/review", json={})

    assert response.status_code == 409


async def test_review_twice_is_409(client, install):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]
    await client.post(f"{URL}/{triage_id}/review", json={})

    assert (await client.post(f"{URL}/{triage_id}/review", json={})).status_code == 409


async def test_get_returns_current_state(client, install):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]

    waiting = (await client.get(f"{URL}/{triage_id}")).json()
    await client.post(f"{URL}/{triage_id}/review", json={})
    done = (await client.get(f"{URL}/{triage_id}")).json()

    assert waiting["status"] == "awaiting_review"
    assert done["status"] == "completed"


async def test_unknown_triage_is_404(client, install):
    install([], [])
    assert (await client.get(f"{URL}/{uuid.uuid4()}")).status_code == 404
    assert (await client.post(f"{URL}/{uuid.uuid4()}/review", json={})).status_code == 404


async def test_other_vet_cannot_read_or_review(client, install, db):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]
    other = User(name="Other", email="other@example.com")
    db.add(other)
    await db.commit()
    headers = {"Authorization": f"Bearer {create_access_token(other.id)}"}

    assert (await client.get(f"{URL}/{triage_id}", headers=headers)).status_code == 404
    assert (
        await client.post(f"{URL}/{triage_id}/review", json={}, headers=headers)
    ).status_code == 404


async def test_requires_auth(anon_client, install):
    install([], [])
    assert (await anon_client.post(URL, json={"text": "x"})).status_code == 401
    assert (await anon_client.get(f"{URL}/{uuid.uuid4()}")).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "  "},
        {"text": "x", "pet_id": 0},
        {"text": "x", "extra": 1},
    ],
)
async def test_validates_request(client, install, payload):
    install([], [])
    assert (await client.post(URL, json=payload)).status_code == 422


async def test_review_validates_level(client, install):
    install([], [])
    response = await client.post(f"{URL}/{uuid.uuid4()}/review", json={"level": "panic"})
    assert response.status_code == 422


async def test_unknown_pet_is_404(client, install):
    install([draft()], [assessment()])
    response = await client.post(URL, json={"text": "Rex vomited", "pet_id": 99})
    assert response.status_code == 404


async def test_known_pet_history_is_sent_to_assessor(client, install, db, pet, vet):
    symptom = Symptom(name="cough")
    db.add(symptom)
    await db.flush()
    from datetime import UTC, datetime, timedelta

    db.add(
        Visit(
            pet_id=pet.id,
            vet_id=vet.id,
            visit_date=datetime.now(UTC) - timedelta(days=5),
            symptoms=[symptom],
        )
    )
    await db.commit()
    assess_llm = install([draft()], [assessment()])

    response = await client.post(URL, json={"text": "Rex vomited", "pet_id": pet.id})

    assert response.status_code == 200
    sent = json.loads(assess_llm.calls[0].messages[1].content)
    assert sent["pet"]["name"] == "Rex"
    assert sent["history"][0].endswith(": cough")


async def test_llm_down_is_503(client, install):
    install([LLMError("down")], [])
    assert (await client.post(URL, json={"text": "Rex vomited"})).status_code == 503


async def test_retrieval_failure_is_503(client, override_db):
    class Broken:
        async def search(self, query, *, k=3, mode="hybrid"):
            raise EmbeddingError("down")

    app.dependency_overrides[get_checkpointer] = lambda: InMemorySaver()
    app.dependency_overrides[get_search_service] = lambda: SearchService(Broken())
    app.dependency_overrides[get_intake_service] = lambda: IntakeService(
        FakeLLM([draft()]), cache_size=0
    )
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM([])

    assert (await client.post(URL, json={"text": "Rex vomited"})).status_code == 503


class RecordingNotifier:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[uuid.UUID, dict]] = []
        self.fail = fail

    async def triage_completed(self, triage_id, result):
        if self.fail:
            raise ConnectionError("broker down")
        self.sent.append((triage_id, result))


@pytest.fixture
def notifier():
    from app.api.dependencies import get_completion_notifier

    n = RecordingNotifier()
    app.dependency_overrides[get_completion_notifier] = lambda: n
    return n


async def test_completed_triage_notifies_once(client, install, notifier):
    install([draft()], [assessment()])

    body = (await client.post(URL, json={"text": "Rex vomited once"})).json()

    assert len(notifier.sent) == 1
    assert str(notifier.sent[0][0]) == body["triage_id"]
    assert notifier.sent[0][1]["level"] == "routine"


async def test_urgent_triage_notifies_only_after_review(client, install, notifier):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]
    assert notifier.sent == []

    await client.post(f"{URL}/{triage_id}/review", json={})

    assert len(notifier.sent) == 1
    assert notifier.sent[0][1]["reviewed"] is True


async def test_get_does_not_resend_notification(client, install, notifier):
    install([draft()], [assessment()])
    triage_id = (await client.post(URL, json={"text": "Rex vomited once"})).json()["triage_id"]

    await client.get(f"{URL}/{triage_id}")

    assert len(notifier.sent) == 1


async def test_notification_failure_does_not_break_the_response(client, install):
    from app.api.dependencies import get_completion_notifier

    install([draft()], [assessment()])
    app.dependency_overrides[get_completion_notifier] = lambda: RecordingNotifier(fail=True)

    response = await client.post(URL, json={"text": "Rex vomited once"})

    assert response.status_code == 200
    assert response.json()["status"] == "completed"


@pytest.fixture
def published():
    from app.api.dependencies import get_event_publisher
    from app.events.publisher import InMemoryEventPublisher

    publisher = InMemoryEventPublisher()
    app.dependency_overrides[get_event_publisher] = lambda: publisher
    return publisher


async def test_completed_triage_publishes_event_without_clinical_text(
    client, install, published, vet
):
    install([draft()], [assessment()])

    body = (await client.post(URL, json={"text": "Rex vomited once"})).json()

    [event] = published.events
    assert event.type == "triage.completed"
    assert event.detail["triage_id"] == body["triage_id"]
    assert event.detail["vet_id"] == vet.id
    assert event.detail["level"] == "routine"
    assert "reasons" not in event.detail
    assert "red_flags" not in event.detail


async def test_urgent_triage_publishes_only_after_review(client, install, published):
    install([draft(red_flags=["seizure"])], [assessment(level="urgent")])
    triage_id = (await client.post(URL, json={"text": "Rex had a seizure"})).json()["triage_id"]
    assert published.events == []

    await client.post(f"{URL}/{triage_id}/review", json={})

    [event] = published.events
    assert event.detail["level"] == "urgent"
    assert event.detail["reviewed"] is True
