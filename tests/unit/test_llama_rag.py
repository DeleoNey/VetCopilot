from pathlib import Path

import pytest

from app.rag.llama_rag import (
    HashingLlamaEmbedding,
    LlamaRetriever,
    build_nodes,
    load_llama_documents,
)

CORPUS = Path(__file__).resolve().parents[2] / "corpus"


@pytest.fixture(scope="module")
def retriever():
    return LlamaRetriever.from_directory(CORPUS, HashingLlamaEmbedding())


def test_reader_loads_every_markdown_file():
    assert len(load_llama_documents(CORPUS)) == 10


def test_title_only_nodes_are_dropped():
    nodes = build_nodes(load_llama_documents(CORPUS))
    assert nodes
    assert all(n.get_content().strip() != "" for n in nodes)
    assert not any(
        "\n" not in n.get_content().strip() and n.get_content().strip().startswith("#")
        for n in nodes
    )


def test_chunks_have_sequential_numbers_and_metadata(retriever):
    by_doc: dict[str, list[int]] = {}
    for chunk in retriever._chunks.values():
        by_doc.setdefault(chunk.doc_id, []).append(chunk.chunk_no)
        assert chunk.title and chunk.heading and chunk.version
    assert len(by_doc) == 10
    assert all(sorted(nums) == list(range(len(nums))) for nums in by_doc.values())


@pytest.mark.parametrize(
    "query,expected_doc",
    [
        ("my cat cannot pee and keeps straining in the litter box", "feline-urinary-blockage"),
        ("dog ate chocolate", "toxic-foods"),
        ("when are puppy booster shots given", "puppy-vaccination"),
    ],
)
@pytest.mark.parametrize("mode", ["hybrid", "keyword"])
async def test_search_finds_expected_document_in_top3(retriever, query, expected_doc, mode):
    hits = await retriever.search(query, k=3, mode=mode)
    assert expected_doc in [h.chunk.doc_id for h in hits]


async def test_vector_mode_finds_document_with_overlapping_vocabulary(retriever):
    hits = await retriever.search("dog seizure emergency", k=3, mode="vector")
    assert hits[0].chunk.doc_id == "canine-seizures"


async def test_search_respects_k(retriever):
    assert len(await retriever.search("dog", k=2)) == 2


async def test_keyword_search_without_match_returns_no_relevant_hits(retriever):
    hits = await retriever.search("zzzzqqqq", k=3, mode="keyword")
    assert all(h.score == 0 for h in hits)
