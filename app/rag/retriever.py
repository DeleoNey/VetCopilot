from dataclasses import dataclass
from typing import Literal, Protocol

from app.rag.chunking import Chunk
from app.rag.embeddings import Embedder
from app.rag.store import ChunkStore, ScoredChunk

Mode = Literal["hybrid", "vector", "keyword"]


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float


def reciprocal_rank_fusion(rankings: list[list[ScoredChunk]], *, k: int = 60) -> list[SearchHit]:
    scores: dict[tuple[str, int], float] = {}
    chunks: dict[tuple[str, int], Chunk] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            key = (item.chunk.doc_id, item.chunk.chunk_no)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
            chunks[key] = item.chunk
    ordered = sorted(scores, key=lambda key: scores[key], reverse=True)
    return [SearchHit(chunks[key], scores[key]) for key in ordered]


class Searcher(Protocol):
    async def search(self, query: str, *, k: int = 3, mode: Mode = "hybrid") -> list[SearchHit]: ...


class Retriever:
    def __init__(self, embedder: Embedder, store: ChunkStore, *, candidates: int = 10) -> None:
        self.embedder = embedder
        self.store = store
        self.candidates = candidates

    async def search(self, query: str, *, k: int = 3, mode: Mode = "hybrid") -> list[SearchHit]:
        rankings: list[list[ScoredChunk]] = []
        if mode in ("hybrid", "vector"):
            [vector] = await self.embedder.embed([query])
            rankings.append(await self.store.vector_search(vector, self.candidates))
        if mode in ("hybrid", "keyword"):
            rankings.append(await self.store.keyword_search(query, self.candidates))
        return reciprocal_rank_fusion(rankings)[:k]
