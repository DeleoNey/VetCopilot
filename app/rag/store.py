import math
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from app.rag.chunking import Chunk
from app.rag.embeddings import cosine, tokenize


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


class InMemoryChunkStore:
    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self._chunks: dict[str, list[StoredChunk]] = {}
        self.k1 = k1
        self.b = b

    async def get_version(self, doc_id: str) -> str | None:
        chunks = self._chunks.get(doc_id)
        return chunks[0].chunk.version if chunks else None

    async def replace_document(self, doc_id: str, chunks: list[StoredChunk]) -> None:
        if chunks:
            self._chunks[doc_id] = list(chunks)
        else:
            self._chunks.pop(doc_id, None)

    def _all(self) -> list[StoredChunk]:
        return [c for chunks in self._chunks.values() for c in chunks]

    async def vector_search(self, embedding: list[float], k: int) -> list[ScoredChunk]:
        scored = [ScoredChunk(c.chunk, cosine(embedding, c.embedding)) for c in self._all()]
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:k]

    async def keyword_search(self, query: str, k: int) -> list[ScoredChunk]:
        stored = self._all()
        if not stored:
            return []
        docs = [Counter(tokenize(f"{c.chunk.heading} {c.chunk.text}")) for c in stored]
        lengths = [sum(d.values()) for d in docs]
        avg = sum(lengths) / len(lengths) or 1.0
        n = len(docs)
        scored: list[ScoredChunk] = []
        for stored_chunk, counts, length in zip(stored, docs, lengths, strict=True):
            score = 0.0
            for term in set(tokenize(query)):
                tf = counts.get(term, 0)
                if tf == 0:
                    continue
                df = sum(1 for d in docs if term in d)
                idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
                norm = tf + self.k1 * (1 - self.b + self.b * length / avg)
                score += idf * tf * (self.k1 + 1) / norm
            if score > 0:
                scored.append(ScoredChunk(stored_chunk.chunk, score))
        scored.sort(key=lambda s: s.score, reverse=True)
        return scored[:k]

    async def chunks_per_document(self) -> list[DocStat]:
        stats = [DocStat(doc_id, len(chunks)) for doc_id, chunks in self._chunks.items()]
        return sorted(stats, key=lambda s: (-s.chunks, s.doc_id))
