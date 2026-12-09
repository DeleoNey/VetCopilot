from pathlib import Path

import pytest

from app.rag.chunking import Chunk, Document, load_corpus
from app.rag.embeddings import HashingEmbedder
from app.rag.ingest import ingest_documents
from app.rag.retriever import Retriever, reciprocal_rank_fusion
from app.rag.store import ScoredChunk
from evals.fakes import InMemoryChunkStore

CORPUS = Path(__file__).resolve().parents[2] / "corpus"


def make_chunk(doc_id: str, no: int, text: str = "t") -> Chunk:
    return Chunk(doc_id, no, "Title", "Head", text, "v1")


@pytest.fixture
async def indexed():
    embedder = HashingEmbedder()
    store = InMemoryChunkStore()
    report = await ingest_documents(load_corpus(CORPUS), embedder, store)
    return embedder, store, report


def test_rrf_prefers_items_ranked_high_in_both_lists():
    a, b, c = make_chunk("a", 0), make_chunk("b", 0), make_chunk("c", 0)
    first = [ScoredChunk(a, 9), ScoredChunk(b, 8), ScoredChunk(c, 7)]
    second = [ScoredChunk(b, 9), ScoredChunk(a, 8)]
    hits = reciprocal_rank_fusion([first, second])
    assert [h.chunk.doc_id for h in hits] == ["a", "b", "c"]
    assert hits[0].score == pytest.approx(1 / 61 + 1 / 62)


def test_rrf_with_no_rankings_is_empty():
    assert reciprocal_rank_fusion([]) == []


async def test_ingest_stores_every_document(indexed):
    _, store, report = indexed
    assert len(report.ingested) == 10
    assert report.skipped == []
    assert sum(s.chunks for s in await store.chunks_per_document()) == report.chunks


async def test_second_ingest_skips_unchanged_documents(indexed):
    embedder, store, _ = indexed
    again = await ingest_documents(load_corpus(CORPUS), embedder, store)
    assert again.ingested == []
    assert len(again.skipped) == 10


async def test_changed_document_is_reindexed_and_old_chunks_replaced():
    embedder, store = HashingEmbedder(), InMemoryChunkStore()
    v1 = Document("d", "T", "# T\n\n## A\n\nalpha text", "v1")
    v2 = Document("d", "T", "# T\n\n## A\n\nbeta text", "v2")
    await ingest_documents([v1], embedder, store)
    report = await ingest_documents([v2], embedder, store)
    assert report.ingested == ["d"]
    assert await store.get_version("d") == "v2"
    assert [s.chunks for s in await store.chunks_per_document()] == [1]


async def test_force_reindexes_unchanged_documents(indexed):
    embedder, store, _ = indexed
    again = await ingest_documents(load_corpus(CORPUS), embedder, store, force=True)
    assert len(again.ingested) == 10


@pytest.mark.parametrize(
    "query,expected_doc",
    [
        ("my cat cannot pee and keeps straining in the litter box", "feline-urinary-blockage"),
        ("how long should a dog seizure last before it is an emergency", "canine-seizures"),
        ("dog ate chocolate", "toxic-foods"),
        ("when are puppy booster shots given", "puppy-vaccination"),
        ("pet panting heavily in a hot car", "heatstroke"),
    ],
)
async def test_hybrid_search_finds_right_document_in_top3(indexed, query, expected_doc):
    embedder, store, _ = indexed
    hits = await Retriever(embedder, store).search(query, k=3)
    assert expected_doc in [h.chunk.doc_id for h in hits]


async def test_keyword_mode_uses_only_keyword_ranking(indexed):
    embedder, store, _ = indexed
    hits = await Retriever(embedder, store).search("xylitol", k=2, mode="keyword")
    assert hits[0].chunk.doc_id in {"toxic-foods", "dental-care"}


async def test_keyword_search_without_matches_is_empty(indexed):
    embedder, store, _ = indexed
    assert await Retriever(embedder, store).search("zzzzqqqq", mode="keyword") == []


async def test_search_on_empty_store_returns_nothing():
    retriever = Retriever(HashingEmbedder(), InMemoryChunkStore())
    assert await retriever.search("anything") == []


async def test_hits_carry_source_metadata(indexed):
    embedder, store, _ = indexed
    [hit] = await Retriever(embedder, store).search("seizure", k=1)
    assert hit.chunk.doc_id and hit.chunk.title and hit.chunk.version
