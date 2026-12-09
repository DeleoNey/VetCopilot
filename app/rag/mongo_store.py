from pymongo import ASCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.rag.chunking import Chunk
from app.rag.embeddings import cosine
from app.rag.store import DocStat, ScoredChunk, StoredChunk


def _to_chunk(doc: dict) -> Chunk:
    return Chunk(
        doc_id=doc["doc_id"],
        chunk_no=doc["chunk_no"],
        title=doc["title"],
        heading=doc["heading"],
        text=doc["text"],
        version=doc["version"],
    )


class MongoChunkStore:
    def __init__(self, database: AsyncDatabase) -> None:
        self.client = database.client
        self.documents = database["documents"]
        self.chunks = database["chunks"]

    @classmethod
    def from_url(cls, url: str, database: str) -> MongoChunkStore:
        return cls(AsyncMongoClient(url, serverSelectionTimeoutMS=3000)[database])

    async def ensure_indexes(self) -> None:
        await self.documents.create_index("doc_id", unique=True)
        await self.chunks.create_index(
            [("doc_id", ASCENDING), ("chunk_no", ASCENDING)], unique=True
        )
        await self.chunks.create_index([("heading", "text"), ("text", "text")])

    async def get_version(self, doc_id: str) -> str | None:
        doc = await self.documents.find_one({"doc_id": doc_id})
        return doc["version"] if doc else None

    async def replace_document(self, doc_id: str, chunks: list[StoredChunk]) -> None:
        async with self.client.start_session() as session:
            await session.with_transaction(lambda s: self._replace(s, doc_id, chunks))

    async def _replace(self, session, doc_id: str, chunks: list[StoredChunk]) -> None:
        await self.documents.delete_one({"doc_id": doc_id}, session=session)
        await self.chunks.delete_many({"doc_id": doc_id}, session=session)
        if not chunks:
            return
        await self.chunks.insert_many(
            [
                {
                    "doc_id": c.chunk.doc_id,
                    "chunk_no": c.chunk.chunk_no,
                    "title": c.chunk.title,
                    "heading": c.chunk.heading,
                    "text": c.chunk.text,
                    "version": c.chunk.version,
                    "embedding": c.embedding,
                    "embedding_model": c.embedding_model,
                }
                for c in chunks
            ],
            session=session,
        )
        await self.documents.insert_one(
            {
                "doc_id": doc_id,
                "title": chunks[0].chunk.title,
                "version": chunks[0].chunk.version,
            },
            session=session,
        )

    async def vector_search(self, embedding: list[float], k: int) -> list[ScoredChunk]:
        scored = [
            ScoredChunk(_to_chunk(doc), cosine(embedding, doc["embedding"]))
            async for doc in self.chunks.find({})
        ]
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:k]

    async def keyword_search(self, query: str, k: int) -> list[ScoredChunk]:
        cursor = (
            self.chunks.find(
                {"$text": {"$search": query}},
                {"score": {"$meta": "textScore"}},
            )
            .sort([("score", {"$meta": "textScore"})])
            .limit(k)
        )
        return [ScoredChunk(_to_chunk(doc), doc["score"]) async for doc in cursor]

    async def chunks_per_document(self) -> list[DocStat]:
        pipeline = [
            {"$group": {"_id": "$doc_id", "chunks": {"$sum": 1}}},
            {"$sort": {"chunks": -1, "_id": 1}},
        ]
        cursor = await self.chunks.aggregate(pipeline)
        return [DocStat(doc["_id"], doc["chunks"]) async for doc in cursor]
