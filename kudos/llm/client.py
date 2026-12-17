"""OpenAI-compatible Chat Completions client with SSE streaming.

Works against Ollama's `/v1` endpoint, LM Studio, vLLM, llama.cpp server, and
remote OpenAI APIs. No vendor SDK: raw httpx + a defensive SSE parser, because
field names for reasoning content vary between servers (Ollama uses
`reasoning` while streaming but `reasoning_content` in non-streaming replies).
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx

from kudos.llm.events import ContentDelta, ReasoningDelta, ToolCallDelta

DEFAULT_TIMEOUT = 300.0

# Fields servers may use for native reasoning output, most common first.
REASONING_FIELDS = ("reasoning", "reasoning_content", "thinking", "reasoning_text")


class LLMError(RuntimeError):
    """Raised when the endpoint is unreachable or returns an error."""


def _content_text(message: dict[str, Any]) -> str:
    """Extract text from a message/delta `content` field, defensively."""
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        # Some servers send content as a list of parts.
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return ""


def _reasoning_text(message: dict[str, Any]) -> str:
    for field in REASONING_FIELDS:
        value = message.get(field)
        if isinstance(value, str) and value:
            return value
    return ""


def _error_detail(body: str, status_code: int) -> str:
    try:
        data = json.loads(body)
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                message = error.get("message")
                if isinstance(message, str) and message:
                    return message
            elif isinstance(error, str) and error:
                return error
            message = data.get("message")
            if isinstance(message, str) and message:
                return message
    except json.JSONDecodeError:
        pass
    snippet = body.strip()
    return snippet[:200] if snippet else f"HTTP {status_code}"


class OpenAICompatibleClient:
    """Async client for any OpenAI-compatible chat completions endpoint."""

    def __init__(
        self,
        endpoint: str,
        model: str,
        api_key: str = "",
        timeout: float = DEFAULT_TIMEOUT,
        http_client: httpx.AsyncClient | None = None,
    ):
        base = endpoint.strip().rstrip("/")
        if not base:
            raise LLMError("Endpoint is empty.")
        self.endpoint = base
        self.model = model
        self.api_key = api_key.strip()
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout)

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> OpenAICompatibleClient:
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.aclose()

    def _payload(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        stream: bool,
        tools: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        return payload

    async def stream(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> AsyncIterator[Any]:
        """Stream a chat completion, yielding ContentDelta/ReasoningDelta/ToolCallDelta."""
        payload = self._payload(messages, stream=True, tools=tools)
        try:
            async with self._client.stream(
                "POST",
                f"{self.endpoint}/chat/completions",
                json=payload,
                headers=self._headers(),
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", "replace")
                    raise LLMError(
                        f"Endpoint error (HTTP {response.status_code}): "
                        f"{_error_detail(body, response.status_code)}"
                    )
                async for line in response.aiter_lines():
                    parsed = self._parse_sse_line(line)
                    if parsed is None:
                        continue
                    if parsed == "__DONE__":
                        return
                    for event in parsed:
                        yield event
        except httpx.HTTPError as error:
            raise LLMError(f"Could not reach {self.endpoint}: {error}") from error

    async def complete(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> str:
        """Non-streaming completion; returns the message content as text."""
        payload = self._payload(messages, stream=False, tools=tools)
        try:
            response = await self._client.post(
                f"{self.endpoint}/chat/completions",
                json=payload,
                headers=self._headers(),
            )
        except httpx.HTTPError as error:
            raise LLMError(f"Could not reach {self.endpoint}: {error}") from error
        if response.status_code >= 400:
            detail = _error_detail(response.text, response.status_code)
            raise LLMError(f"Endpoint error (HTTP {response.status_code}): {detail}")
        try:
            data = response.json()
        except json.JSONDecodeError as error:
            raise LLMError("Endpoint returned invalid JSON.") from error
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LLMError("Endpoint response contained no choices.")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise LLMError("Endpoint response contained no message.")
        return _content_text(message).strip()

    async def list_models(self) -> list[str]:
        """Best-effort model list via GET /models (OpenAI-compatible)."""
        try:
            response = await self._client.get(
                f"{self.endpoint}/models", headers=self._headers()
            )
        except httpx.HTTPError as error:
            raise LLMError(f"Could not reach {self.endpoint}: {error}") from error
        if response.status_code >= 400:
            detail = _error_detail(response.text, response.status_code)
            raise LLMError(f"Endpoint error (HTTP {response.status_code}): {detail}")
        try:
            data = response.json()
        except json.JSONDecodeError as error:
            raise LLMError("Endpoint returned invalid JSON.") from error
        models = data.get("data") if isinstance(data, dict) else None
        if not isinstance(models, list):
            return []
        names: list[str] = []
        for entry in models:
            if isinstance(entry, dict):
                name = entry.get("id") or entry.get("name")
                if name:
                    names.append(str(name))
            elif isinstance(entry, str):
                names.append(entry)
        return names

    @staticmethod
    def _parse_sse_line(line: str) -> list[Any] | str | None:
        """Parse one SSE line.

        Returns a list of events (possibly empty), the string '__DONE__', or
        None for lines to skip. Handles keep-alive comments, blank lines, and
        malformed JSON (skipped) because some servers emit non-JSON frames.
        """
        stripped = line.strip()
        if not stripped or stripped.startswith(":"):
            return None
        if not stripped.startswith("data:"):
            return None
        payload = stripped[len("data:"):].strip()
        if not payload:
            return None
        if payload == "[DONE]":
            return "__DONE__"
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        choice = choices[0]
        if not isinstance(choice, dict):
            return None
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            # Some servers put the full message under `message` in stream frames.
            delta = choice.get("message")
        if not isinstance(delta, dict):
            return None

        events: list[Any] = []
        reasoning = _reasoning_text(delta)
        if reasoning:
            events.append(ReasoningDelta(reasoning))
        content = _content_text(delta)
        if content:
            events.append(ContentDelta(content))
        raw_calls = delta.get("tool_calls")
        if isinstance(raw_calls, list):
            for raw in raw_calls:
                if not isinstance(raw, dict):
                    continue
                index = raw.get("index", 0)
                try:
                    index = int(index)
                except (TypeError, ValueError):
                    index = 0
                function = raw.get("function") if isinstance(raw.get("function"), dict) else {}
                events.append(
                    ToolCallDelta(
                        index=index,
                        call_id=raw.get("id") if isinstance(raw.get("id"), str) else None,
                        name=function.get("name") if isinstance(function.get("name"), str) else None,
                        arguments=function.get("arguments")
                        if isinstance(function.get("arguments"), str)
                        else "",
                    )
                )
        return events