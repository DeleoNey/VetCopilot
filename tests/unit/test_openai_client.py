import json

import httpx
import pytest

from app.ai.llm.base import LLMError, LLMMessage
from app.ai.llm.openai_client import OpenAICompatibleClient

MESSAGES = [LLMMessage("system", "rules"), LLMMessage("user", "hello")]


def completion(content="{}", model="m1", usage=True, choices=None):
    body = {
        "id": "cmpl-1",
        "object": "chat.completion",
        "created": 1,
        "model": model,
        "choices": choices
        if choices is not None
        else [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
    }
    if usage:
        body["usage"] = {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12}
    return httpx.Response(200, json=body)


def make_client(handler, **kwargs):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatibleClient(
        base_url="http://llm.test/v1",
        api_key="secret-key",
        model="m1",
        max_retries=0,
        http_client=http,
        **kwargs,
    )


async def test_sends_chat_completion_request_and_parses_reply():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return completion('{"ok": true}')

    client = make_client(handler)

    reply = await client.complete(MESSAGES, temperature=0.2, max_tokens=100)

    assert seen["path"] == "/v1/chat/completions"
    assert seen["auth"] == "Bearer secret-key"
    assert seen["body"]["model"] == "m1"
    assert seen["body"]["messages"] == [
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "hello"},
    ]
    assert seen["body"]["temperature"] == 0.2
    assert seen["body"]["max_tokens"] == 100
    assert "response_format" not in seen["body"]
    assert reply.text == '{"ok": true}'
    assert reply.model == "m1"
    assert (reply.prompt_tokens, reply.completion_tokens) == (5, 7)
    assert reply.latency_ms >= 0


async def test_json_schema_is_sent_as_response_format():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return completion()

    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    await make_client(handler).complete(MESSAGES, json_schema=schema)

    response_format = seen["body"]["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["schema"] == schema


async def test_json_object_mode_for_servers_without_schema_support():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return completion()

    client = make_client(handler, structured_output="json_object")
    await client.complete(MESSAGES, json_schema={"type": "object"})

    assert seen["body"]["response_format"] == {"type": "json_object"}


async def test_missing_usage_gives_none_tokens():
    client = make_client(lambda request: completion(usage=False))
    reply = await client.complete(MESSAGES)
    assert reply.prompt_tokens is None
    assert reply.completion_tokens is None


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"error": {"message": "boom"}}),
        httpx.Response(401, json={"error": {"message": "bad key"}}),
        httpx.Response(429, json={"error": {"message": "slow down"}}),
    ],
    ids=["500", "401", "429"],
)
async def test_http_errors_become_llm_error(response):
    client = make_client(lambda request: response)
    with pytest.raises(LLMError):
        await client.complete(MESSAGES)


async def test_timeout_becomes_llm_error():
    def handler(request):
        raise httpx.ReadTimeout("too slow", request=request)

    with pytest.raises(LLMError):
        await make_client(handler).complete(MESSAGES)


async def test_connection_error_becomes_llm_error():
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(LLMError):
        await make_client(handler).complete(MESSAGES)


@pytest.mark.parametrize(
    "response",
    [
        completion(choices=[]),
        completion(
            choices=[
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": None},
                    "finish_reason": "stop",
                }
            ]
        ),
    ],
    ids=["no-choices", "null-content"],
)
async def test_empty_reply_becomes_llm_error(response):
    client = make_client(lambda request: response)
    with pytest.raises(LLMError):
        await client.complete(MESSAGES)
