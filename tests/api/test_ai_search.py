from pathlib import Path

import pytest

from app.api.dependencies import get_search_service
from app.main import app
from app.rag.chunking import load_corpus
from app.rag.embeddings import EmbeddingError, HashingEmbedder
from app.rag.ingest import ingest_documents
from app.rag.retriever import Retriever
from app.rag.store import InMemoryChunkStore
from app.services.search_service import SearchService

URL = "/api/v1/ai/search"
CORPUS = Path(__file__).resolve().parents[2] / "corpus"


@pytest.fixture
async def use_search(override_db):
    embedder = HashingEmbedder()
    store = InMemoryChunkStore()
    await ingest_documents(load_corpus(CORPUS), embedder, store)
    service = SearchService(Retriever(embedder, store))
    app.dependency_overrides[get_search_service] = lambda: service
    return service


async def test_search_returns_cited_chunks(client, use_search):
    response = await client.post(URL, json={"query": "dog seizure emergency", "k": 2})

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "dog seizure emergency"
    assert len(body["results"]) == 2
    first = body["results"][0]
    assert first["doc_id"] == "canine-seizures"
    assert {"title", "heading", "chunk_no", "version", "text", "score"} <= set(first)


async def test_search_requires_auth(anon_client, use_search):
    assert (await anon_client.post(URL, json={"query": "x"})).status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"query": "   "},
        {"query": "x", "k": 0},
        {"query": "x", "k": 11},
        {"query": "x", "mode": "magic"},
        {"query": "x" * 501},
        {"query": "x", "extra": 1},
    ],
)
async def test_search_validates_payload(client, use_search, payload):
    assert (await client.post(URL, json=payload)).status_code == 422


async def test_search_maps_embedding_failure_to_503(client, override_db):
    class BrokenEmbedder:
        model = "broken"

        async def embed(self, texts):
            raise EmbeddingError("down")

    service = SearchService(Retriever(BrokenEmbedder(), InMemoryChunkStore()))
    app.dependency_overrides[get_search_service] = lambda: service

    response = await client.post(URL, json={"query": "cough"})

    assert response.status_code == 503
