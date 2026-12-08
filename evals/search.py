import argparse
import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

from llama_index.core.base.embeddings.base import BaseEmbedding

from app.rag.chunking import load_corpus
from app.rag.embeddings import Embedder, HashingEmbedder
from app.rag.ingest import ingest_documents
from app.rag.llama_rag import HashingLlamaEmbedding, LlamaRetriever, ollama_embedding
from app.rag.retriever import Mode, Retriever, Searcher
from app.rag.store import InMemoryChunkStore

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "evals" / "datasets" / "search.jsonl"
CORPUS = ROOT / "corpus"


@dataclass(frozen=True)
class SearchMetrics:
    cases: int
    hit_at_1: float
    hit_at_3: float
    mrr: float


def load_cases(path: Path = DATASET) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def reciprocal_rank(ranked_doc_ids: list[str], expected: str) -> float:
    for rank, doc_id in enumerate(ranked_doc_ids, start=1):
        if doc_id == expected:
            return 1.0 / rank
    return 0.0


def dedupe(doc_ids: list[str]) -> list[str]:
    return list(dict.fromkeys(doc_ids))


async def evaluate(
    retriever: Searcher, cases: list[dict], *, mode: Mode, depth: int = 10
) -> SearchMetrics:
    rr: list[float] = []
    for case in cases:
        hits = await retriever.search(case["question"], k=depth, mode=mode)
        rr.append(reciprocal_rank(dedupe([h.chunk.doc_id for h in hits]), case["doc_id"]))
    n = len(cases)
    return SearchMetrics(
        cases=n,
        hit_at_1=sum(1 for r in rr if r == 1.0) / n,
        hit_at_3=sum(1 for r in rr if r >= 1 / 3) / n,
        mrr=sum(rr) / n,
    )


async def build_retriever(embedder: Embedder) -> Retriever:
    store = InMemoryChunkStore()
    await ingest_documents(load_corpus(CORPUS), embedder, store)
    return Retriever(embedder, store)


async def main(embedder: Embedder, llama_embedding: BaseEmbedding) -> None:
    cases = load_cases()
    implementations: dict[str, Searcher] = {
        "custom": await build_retriever(embedder),
        "llamaindex": LlamaRetriever.from_directory(CORPUS, llama_embedding),
    }
    print(f"embedder={embedder.model} cases={len(cases)}")
    print(f"{'impl':<12}{'mode':<10}{'hit@1':>8}{'hit@3':>8}{'mrr':>8}")
    for name, retriever in implementations.items():
        for mode in ("keyword", "vector", "hybrid"):
            m = await evaluate(retriever, cases, mode=mode)
            print(f"{name:<12}{mode:<10}{m.hit_at_1:>8.2f}{m.hit_at_3:>8.2f}{m.mrr:>8.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--embedder", choices=["hashing", "ollama"], default="hashing")
    parser.add_argument("--model", default="nomic-embed-text")
    args = parser.parse_args()
    if args.embedder == "ollama":
        from app.core.config import settings
        from app.rag.embeddings import OpenAICompatibleEmbedder

        chosen: Embedder = OpenAICompatibleEmbedder(
            settings.llm_base_url, settings.llm_api_key, args.model
        )
        llama_chosen = ollama_embedding(settings.llm_base_url, settings.llm_api_key, args.model)
    else:
        chosen = HashingEmbedder()
        llama_chosen = HashingLlamaEmbedding()
    asyncio.run(main(chosen, llama_chosen))
