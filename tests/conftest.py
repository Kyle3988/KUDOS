"""Shared test helpers: a scripted fake LLM client and an event collector."""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture
def anyio_backend() -> str:
    """Run async tests on asyncio only (deterministic, fast)."""
    return "asyncio"


@pytest.fixture(autouse=True)
def isolated_user_dirs(tmp_path, monkeypatch):
    """Keep tests away from the real user config/data directories."""
    from kudos import paths

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data"))
    monkeypatch.delenv("KUDOS_CONFIG_DIR", raising=False)
    monkeypatch.delenv("KUDOS_DATA_DIR", raising=False)
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path / "empty-legacy-project")
    return tmp_path


class FakeClient:
    """Replays queued responses for stream()/complete() without network access."""

    def __init__(self) -> None:
        self.responses: list[Any] = []
        self.calls: list[dict[str, Any]] = []

    def queue_stream(self, events: list[Any]) -> None:
        self.responses.append(list(events))

    def queue_complete(self, response: Any) -> None:
        """Queue a string (the reply) or an Exception instance (to raise)."""
        self.responses.append(response)

    async def stream(self, messages, *, tools=None):
        self.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
        if not self.responses:
            raise AssertionError("FakeClient.stream called without a queued response")
        response = self.responses.pop(0)
        for event in response:
            yield event

    async def complete(self, messages, *, tools=None):
        self.calls.append({"kind": "complete", "messages": list(messages), "tools": tools})
        if not self.responses:
            raise AssertionError("FakeClient.complete called without a queued response")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def aclose(self) -> None:
        """ChatScreen closes its client on unmount."""


class EventCollector:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def __call__(self, event) -> None:
        self.events.append(event)

    def of_type(self, event_type):
        return [event for event in self.events if isinstance(event, event_type)]