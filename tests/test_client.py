import json

import httpx
import pytest

from kudos.llm.client import LLMError, OpenAICompatibleClient
from kudos.llm.events import ContentDelta, ReasoningDelta, ToolCallDelta


def sse_response(frames: list[str], status: int = 200) -> httpx.Response:
    body = "".join(f"data: {frame}\n\n" for frame in frames)
    return httpx.Response(
        status,
        text=body,
        headers={"content-type": "text/event-stream"},
    )


def make_client(handler) -> OpenAICompatibleClient:
    transport = httpx.MockTransport(handler)
    http_client = httpx.AsyncClient(transport=transport)
    return OpenAICompatibleClient(
        "http://fake:1234/v1", "test-model", http_client=http_client
    )


def frame(delta: dict) -> str:
    return json.dumps({"choices": [{"delta": delta}]})


async def collect(client, messages=None, tools=None):
    events = []
    async for event in client.stream(
        messages or [{"role": "user", "content": "hi"}], tools=tools
    ):
        events.append(event)
    return events


@pytest.mark.anyio
async def test_stream_content_and_reasoning():
    def handler(request):
        return sse_response(
            [
                frame({"reasoning": "let me think"}),
                frame({"content": "Hello"}),
                frame({"content": " there"}),
                "[DONE]",
            ]
        )

    client = make_client(handler)
    events = await collect(client)
    reasoning = "".join(e.text for e in events if isinstance(e, ReasoningDelta))
    content = "".join(e.text for e in events if isinstance(e, ContentDelta))
    assert reasoning == "let me think"
    assert content == "Hello there"


@pytest.mark.anyio
@pytest.mark.parametrize(
    "field", ["reasoning", "reasoning_content", "thinking", "reasoning_text"]
)
async def test_reasoning_field_variants(field):
    def handler(request):
        return sse_response([frame({field: "deep thought"})])

    client = make_client(handler)
    events = await collect(client)
    assert any(
        isinstance(e, ReasoningDelta) and e.text == "deep thought" for e in events
    )


@pytest.mark.anyio
async def test_tool_call_deltas_accumulate_by_index():
    def handler(request):
        return sse_response(
            [
                frame(
                    {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "function": {"name": "note_character", "arguments": ""},
                            }
                        ]
                    }
                ),
                frame(
                    {
                        "tool_calls": [
                            {"index": 0, "function": {"arguments": '{"no'}}
                        ]
                    }
                ),
                frame(
                    {
                        "tool_calls": [
                            {"index": 0, "function": {"arguments": 'te": "x"}'}}
                        ]
                    }
                ),
                "[DONE]",
            ]
        )

    client = make_client(handler)
    events = await collect(client)
    tool_events = [e for e in events if isinstance(e, ToolCallDelta)]
    assert len(tool_events) == 3
    assert tool_events[0].call_id == "call_1"
    assert tool_events[0].name == "note_character"
    arguments = "".join(e.arguments for e in tool_events)
    assert json.loads(arguments) == {"note": "x"}


@pytest.mark.anyio
async def test_sse_noise_is_skipped():
    def handler(request):
        body = (
            ": keep-alive\n\n"
            + "data: not-json\n\n"
            + 'data: {"choices": []}\n\n'
            + 'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
            + "data: [DONE]\n\n"
        )
        return httpx.Response(
            200, text=body, headers={"content-type": "text/event-stream"}
        )

    client = make_client(handler)
    events = await collect(client)
    assert len(events) == 1
    assert isinstance(events[0], ContentDelta)
    assert events[0].text == "ok"


@pytest.mark.anyio
async def test_http_error_raises_llm_error():
    def handler(request):
        return httpx.Response(
            404,
            json={"error": {"message": "model not found"}},
        )

    client = make_client(handler)
    with pytest.raises(LLMError, match="model not found"):
        await collect(client)


@pytest.mark.anyio
async def test_complete_returns_content():
    def handler(request):
        payload = {
            "choices": [{"message": {"role": "assistant", "content": "  summarized!  "}}]
        }
        return httpx.Response(200, json=payload)

    client = make_client(handler)
    result = await client.complete([{"role": "user", "content": "hi"}])
    assert result == "summarized!"


@pytest.mark.anyio
async def test_complete_error_status():
    def handler(request):
        return httpx.Response(500, text="boom")

    client = make_client(handler)
    with pytest.raises(LLMError, match="HTTP 500"):
        await client.complete([{"role": "user", "content": "hi"}])


@pytest.mark.anyio
async def test_complete_no_choices():
    def handler(request):
        return httpx.Response(200, json={"choices": []})

    client = make_client(handler)
    with pytest.raises(LLMError, match="no choices"):
        await client.complete([{"role": "user", "content": "hi"}])


@pytest.mark.anyio
async def test_list_models():
    def handler(request):
        return httpx.Response(
            200, json={"data": [{"id": "qwen3:8b"}, {"id": "llama3.1:8b"}]}
        )

    client = make_client(handler)
    models = await client.list_models()
    assert models == ["qwen3:8b", "llama3.1:8b"]


@pytest.mark.anyio
async def test_request_payload_shape():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("Authorization")
        return sse_response(["[DONE]"])

    client = OpenAICompatibleClient(
        "http://fake:1234/v1/",
        "test-model",
        api_key="sekret",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await collect(client, tools=[{"type": "function", "function": {"name": "x"}}])
    assert seen["body"]["model"] == "test-model"
    assert seen["body"]["stream"] is True
    assert seen["body"]["tool_choice"] == "auto"
    assert seen["auth"] == "Bearer sekret"
    assert client.endpoint == "http://fake:1234/v1"


@pytest.mark.anyio
async def test_connection_error_wrapped():
    def handler(request):
        raise httpx.ConnectError("refused")

    client = make_client(handler)
    with pytest.raises(LLMError, match="Could not reach"):
        await collect(client)