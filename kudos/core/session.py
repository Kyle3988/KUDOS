"""Session domain model: messages, tool calls, memories, and the chat session."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ToolCall:
    """A tool call requested by the model (OpenAI Chat Completions shape)."""

    id: str
    name: str
    arguments: str
    """Raw JSON string of the arguments."""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolCall:
        function = data.get("function") or {}
        return cls(
            id=str(data.get("id") or ""),
            name=str(function.get("name") or data.get("name") or ""),
            arguments=str(function.get("arguments") or data.get("arguments") or ""),
        )


@dataclass
class Message:
    """One conversation message.

    `tool_calls` is set on assistant messages that requested tool execution;
    `tool_call_id` is set on tool result messages. Both are persisted so a
    reloaded chat can be sent back to an OpenAI-compatible server intact.
    """

    role: str
    content: str = ""
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None

    @property
    def is_transcript(self) -> bool:
        """Whether this message belongs in the visible chat transcript."""
        if self.role not in ("user", "assistant"):
            return False
        return bool(self.content) or bool(self.tool_calls)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            data["tool_calls"] = [call.to_dict() for call in self.tool_calls]
        if self.tool_call_id:
            data["tool_call_id"] = self.tool_call_id
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Message:
        raw_calls = data.get("tool_calls") or None
        tool_calls = (
            [ToolCall.from_dict(call) for call in raw_calls] if raw_calls else None
        )
        return cls(
            role=str(data.get("role", "user")),
            content=str(data.get("content") or ""),
            tool_calls=tool_calls,
            tool_call_id=data.get("tool_call_id"),
        )

    def to_api_message(self) -> dict[str, Any]:
        """Render this message for an OpenAI-compatible chat request."""
        data: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.tool_calls:
            data["tool_calls"] = [call.to_dict() for call in self.tool_calls]
        if self.tool_call_id:
            data["tool_call_id"] = self.tool_call_id
        return data


@dataclass
class MemoryEntry:
    """A long-term memory distilled from older messages."""

    content: str
    source_indices: list[int] = field(default_factory=list)
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "source_indices": list(self.source_indices),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MemoryEntry:
        return cls(
            content=str(data.get("content") or ""),
            source_indices=[int(i) for i in data.get("source_indices") or []],
            created_at=str(data.get("created_at") or _now()),
        )


@dataclass
class ChatSession:
    """One saved conversation: system prompt, character notes, messages, memories."""

    title: str
    system_prompt: str
    character_notes: list[str] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    memories: list[MemoryEntry] = field(default_factory=list)
    chat_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    preset_name: str = "Custom"

    def touch(self) -> None:
        self.updated_at = _now()

    def add_character_note(self, note: str) -> None:
        cleaned = note.strip()
        if cleaned and cleaned not in self.character_notes:
            self.character_notes.append(cleaned)
            self.touch()

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "system_prompt": self.system_prompt,
            "character_notes": list(self.character_notes),
            "messages": [message.to_dict() for message in self.messages],
            "memories": [memory.to_dict() for memory in self.memories],
            "chat_id": self.chat_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "preset_name": self.preset_name,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChatSession:
        return cls(
            title=str(data.get("title") or "Untitled chat"),
            system_prompt=str(data.get("system_prompt") or ""),
            character_notes=[str(n) for n in data.get("character_notes") or []],
            messages=[Message.from_dict(m) for m in data.get("messages") or []],
            memories=[MemoryEntry.from_dict(m) for m in data.get("memories") or []],
            chat_id=str(data.get("chat_id") or uuid.uuid4().hex),
            created_at=str(data.get("created_at") or _now()),
            updated_at=str(data.get("updated_at") or _now()),
            preset_name=str(data.get("preset_name") or "Custom"),
        )