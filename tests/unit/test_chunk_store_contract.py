import os
import uuid
from contextlib import asynccontextmanager

import pytest
from pymongo import AsyncMongoClient, MongoClient
from pymongo.errors import PyMongoError

from app.rag.chunking import Chunk
from app.rag.mongo_store import MongoChunkStore
from app.rag.store import StoredChunk
from evals.fakes import InMemoryChunkStore

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017/?directConnection=true")


def stored(doc_id: str, no: int, text: str, embedding: list[float], version: str = "v1"):
    chunk = Chunk(doc_id, no, f"Title {doc_id}", "Head", text, version)
    return StoredChunk(chunk, embedding, "test-model")


@pytest.fixture(scope="session")
def mongo_available() -> bool:
    client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=500)
    try:
        client.admin.command("ping")
    except PyMongoError:
        return False
    finally:
        client.close()
    return True


@asynccontextmanager
async def open_mongo_store():
    client = AsyncMongoClient(MONGO_URL)
    name = f"test_{uuid.uuid4().hex[:8]}"
    mongo_store = MongoChunkStore(client[name])
    await mongo_store.ensure_indexes()
    try:
        yield mongo_store
    finally:
        await client.drop_database(name)
        await client.close()


@pytest.fixture
async def mongo_store(mongo_available):
    if not mongo_available:
        pytest.skip("MongoDB is not reachable")
    async with open_mongo_store() as mongo_store:
        yield mongo_store


@pytest.fixture(params=["memory", "mongo"])
async def store(request, mongo_available):
    if request.param == "memory":
        yield InMemoryChunkStore()
        return
    if not mongo_available:
        pytest.skip("MongoDB is not reachable")
    async with open_mongo_store() as mongo_store:
        yield mongo_store


async def test_get_version_of_unknown_document_is_none(store):
    assert await store.get_version("nope") is None


async def test_replace_document_sets_version(store):
    await store.replace_document("a", [stored("a", 0, "cat food", [1.0, 0.0], "v7")])
    assert await store.get_version("a") == "v7"


async def test_replace_document_removes_old_chunks(store):
    await store.replace_document(
        "a", [stored("a", 0, "one", [1.0, 0.0]), stored("a", 1, "two", [0.0, 1.0])]
    )
    await store.replace_document("a", [stored("a", 0, "three", [1.0, 0.0], "v2")])
    stats = await store.chunks_per_document()
    assert [(s.doc_id, s.chunks) for s in stats] == [("a", 1)]


async def test_vector_search_orders_by_similarity(store):
    await store.replace_document("a", [stored("a", 0, "alpha", [1.0, 0.0])])
    await store.replace_document("b", [stored("b", 0, "beta", [0.0, 1.0])])
    hits = await store.vector_search([0.9, 0.1], k=2)
    assert [h.chunk.doc_id for h in hits] == ["a", "b"]
    assert hits[0].score > hits[1].score


async def test_vector_search_respects_k(store):
    for i in range(3):
        await store.replace_document(f"d{i}", [stored(f"d{i}", 0, "x", [1.0, float(i)])])
    assert len(await store.vector_search([1.0, 0.0], k=2)) == 2


async def test_keyword_search_finds_matching_chunk_only(store):
    await store.replace_document("a", [stored("a", 0, "seizure lasting five minutes", [1.0, 0.0])])
    await store.replace_document("b", [stored("b", 0, "vaccination schedule", [0.0, 1.0])])
    hits = await store.keyword_search("seizure", k=5)
    assert [h.chunk.doc_id for h in hits] == ["a"]


async def test_keyword_search_without_match_is_empty(store):
    await store.replace_document("a", [stored("a", 0, "vaccination", [1.0, 0.0])])
    assert await store.keyword_search("seizure", k=5) == []


async def test_chunks_per_document_is_sorted_by_count(store):
    await store.replace_document("a", [stored("a", 0, "x", [1.0, 0.0])])
    await store.replace_document(
        "b", [stored("b", 0, "x", [1.0, 0.0]), stored("b", 1, "y", [0.0, 1.0])]
    )
    assert [(s.doc_id, s.chunks) for s in await store.chunks_per_document()] == [("b", 2), ("a", 1)]


async def test_mongo_failed_replace_keeps_previous_version(mongo_store):
    await mongo_store.replace_document("a", [stored("a", 0, "old text", [1.0, 0.0], "v1")])
    duplicate_numbers = [
        stored("a", 0, "new", [1.0, 0.0], "v2"),
        stored("a", 0, "dup", [0.0, 1.0], "v2"),
    ]

    with pytest.raises(PyMongoError):
        await mongo_store.replace_document("a", duplicate_numbers)

    assert await mongo_store.get_version("a") == "v1"
    hits = await mongo_store.keyword_search("old", k=5)
    assert [h.chunk.text for h in hits] == ["old text"]
