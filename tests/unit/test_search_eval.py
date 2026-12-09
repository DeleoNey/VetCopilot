from pathlib import Path

import pytest

from app.rag.embeddings import HashingEmbedder
from evals.search import (
    CORPUS,
    build_retriever,
    dedupe,
    evaluate,
    load_cases,
    reciprocal_rank,
)


def test_reciprocal_rank_positions():
    assert reciprocal_rank(["a", "b", "c"], "a") == 1.0
    assert reciprocal_rank(["a", "b", "c"], "c") == pytest.approx(1 / 3)
    assert reciprocal_rank(["a"], "z") == 0.0


def test_dedupe_keeps_first_occurrence_order():
    assert dedupe(["a", "b", "a", "c", "b"]) == ["a", "b", "c"]


def test_dataset_points_to_existing_documents_with_unique_ids():
    cases = load_cases()
    doc_ids = {p.stem for p in Path(CORPUS).glob("*.md")}
    assert len(cases) >= 20
    assert len({c["id"] for c in cases}) == len(cases)
    assert {c["doc_id"] for c in cases} <= doc_ids


async def test_hybrid_search_with_hashing_embedder_meets_baseline():
    retriever = await build_retriever(HashingEmbedder())
    metrics = await evaluate(retriever, load_cases(), mode="hybrid")
    assert metrics.hit_at_3 >= 0.9
    assert metrics.mrr >= 0.8


async def test_hybrid_is_not_worse_than_vector_only_on_hit_at_3():
    retriever = await build_retriever(HashingEmbedder())
    cases = load_cases()
    hybrid = await evaluate(retriever, cases, mode="hybrid")
    vector = await evaluate(retriever, cases, mode="vector")
    assert hybrid.hit_at_3 >= vector.hit_at_3
