from dataclasses import dataclass
from typing import Protocol

from app.rag.chunking import Chunk


@dataclass(frozen=True)
class StoredChunk:
    chunk: Chunk
    embedding: list[float]
    embedding_model: str


@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk
    score: float


@dataclass(frozen=True)
class DocStat:
    doc_id: str
    chunks: int


class ChunkStore(Protocol):
    async def get_version(self, doc_id: str) -> str | None: ...

    async def replace_document(self, doc_id: str, chunks: list[StoredChunk]) -> None: ...

    async def vector_search(self, embedding: list[float], k: int) -> list[ScoredChunk]: ...

    async def keyword_search(self, query: str, k: int) -> list[ScoredChunk]: ...

    async def chunks_per_document(self) -> list[DocStat]: ...
