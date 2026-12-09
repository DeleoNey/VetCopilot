import json

import httpx
import pytest

from app.rag.embeddings import (
    EmbeddingError,
    HashingEmbedder,
    OpenAICompatibleEmbedder,
    cosine,
    normalize,
    tokenize,
)


def test_cosine_of_identical_vectors_is_one():
    assert cosine([1, 2, 3], [1, 2, 3]) == pytest.approx(1.0)


def test_cosine_of_orthogonal_vectors_is_zero():
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)


def test_cosine_with_zero_vector_is_zero():
    assert cosine([0, 0], [1, 1]) == 0.0


def test_cosine_rejects_different_dimensions():
    with pytest.raises(ValueError):
        cosine([1], [1, 2])


def test_normalize_gives_unit_length():
    assert sum(x * x for x in normalize([3, 4])) == pytest.approx(1.0)


def test_normalize_keeps_zero_vector():
    assert normalize([0, 0]) == [0, 0]


def test_tokenize_lowercases_and_stems_plurals_and_gerunds():
    assert tokenize("Vomiting DOGS") == tokenize("vomit dog")


async def test_hashing_embedder_is_deterministic_and_normalized():
    embedder = HashingEmbedder(dim=64)
    first, second = await embedder.embed(["cat vomiting", "cat vomiting"])
    assert first == second
    assert sum(x * x for x in first) == pytest.approx(1.0)


async def test_hashing_embedder_ranks_related_text_higher():
    embedder = HashingEmbedder()
    query, related, unrelated = await embedder.embed(
        ["dog vomiting blood", "vomiting in dogs", "vaccination schedule for puppies"]
    )
    assert cosine(query, related) > cosine(query, unrelated)


async def test_hashing_embedder_empty_text_is_zero_vector():
    [vector] = await HashingEmbedder(dim=8).embed([""])
    assert vector == [0.0] * 8


def embeddings_response(vectors, shuffled=False):
    data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]
    if shuffled:
        data.reverse()
    return httpx.Response(
        200,
        json={
            "object": "list",
            "data": data,
            "model": "embed-m",
            "usage": {"prompt_tokens": 1, "total_tokens": 1},
        },
    )


def make_embedder(handler, **kwargs):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatibleEmbedder(
        base_url="http://llm.test/v1",
        api_key="k",
        model="embed-m",
        max_retries=0,
        http_client=http,
        **kwargs,
    )


async def test_embedder_calls_embeddings_endpoint_and_normalizes():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return embeddings_response([[3.0, 4.0]])

    [vector] = await make_embedder(handler).embed(["hello"])

    assert seen["path"] == "/v1/embeddings"
    assert seen["body"]["model"] == "embed-m"
    assert seen["body"]["input"] == ["hello"]
    assert vector == pytest.approx([0.6, 0.8])


async def test_embedder_batches_requests_and_keeps_order():
    batches = []

    def handler(request):
        inputs = json.loads(request.content)["input"]
        batches.append(inputs)
        return embeddings_response([[float(len(t)), 1.0] for t in inputs], shuffled=True)

    vectors = await make_embedder(handler, batch_size=2).embed(["a", "bb", "ccc"])

    assert batches == [["a", "bb"], ["ccc"]]
    assert vectors == [pytest.approx(normalize([float(n), 1.0])) for n in (1, 2, 3)]


async def test_embedder_maps_http_errors():
    def handler(request):
        return httpx.Response(500, json={"error": "boom"})

    with pytest.raises(EmbeddingError):
        await make_embedder(handler).embed(["x"])


async def test_embedder_detects_size_mismatch():
    def handler(request):
        return embeddings_response([[1.0, 0.0]])

    with pytest.raises(EmbeddingError):
        await make_embedder(handler).embed(["a", "b"])
