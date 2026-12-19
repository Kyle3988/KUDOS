"""Session domain model: messages, tool calls, memories, personas, and the chat session."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid

MODE_CHAT = "chat"
"""One-on-one conversation: a single persona/assistant talking to the user."""

MODE_SCENE = "scene"
"""Multi-persona scene: a Narrator directs personas via tool calls."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_persona_id(name: str, existing: set[str]) -> str:
    """Stable, URL-ish persona id from a name, deduplicated with a numeric suffix.

    Ids are the canonical attribution key for scene transcripts (e.g.
    ``kevin``); a persona keeps its id for the life of the chat, so
    attribution survives reloads.
    """
    base = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not base:
        base = "persona"
    candidate = base
    counter = 2
    while candidate in existing:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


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

    `speaker` carries stable scene attribution (a persona id, e.g. ``kevin``)
    on tool result messages produced by ``trigger_persona`` so the transcript
    can show who said what across reloads. It is ``None`` for 1:1 chats.
    """

    role: str
    content: str = ""
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    speaker: str | None = None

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
        if self.speaker:
            data["speaker"] = self.speaker
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Message:
        raw_calls = data.get("tool_calls") or None
        tool_calls = (
            [ToolCall.from_dict(call) for call in raw_calls] if raw_calls else None
        )
        speaker = data.get("speaker")
        return cls(
            role=str(data.get("role", "user")),
            content=str(data.get("content") or ""),
            tool_calls=tool_calls,
            tool_call_id=data.get("tool_call_id"),
            speaker=str(speaker) if speaker else None,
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
class Persona:
    """A character in a Scene-mode chat.

    Personas are never deleted by being written out of the scene: leaving the
    scene only flips `active` to False. Their character notes and memories
    survive deactivation so a returning persona is the same person.
    """

    id: str
    name: str
    description: str = ""
    """One-sentence description shown by the list_personas tool."""
    character_notes: list[str] = field(default_factory=list)
    memories: list[MemoryEntry] = field(default_factory=list)
    active: bool = True
    deactivated_reason: str = ""
    """In-story reason recorded when the persona was deactivated."""

    def add_character_note(self, note: str) -> None:
        cleaned = note.strip()
        if cleaned and cleaned not in self.character_notes:
            self.character_notes.append(cleaned)

    def add_memory(self, memory: MemoryEntry) -> None:
        if all(existing.content != memory.content for existing in self.memories):
            self.memories.append(memory)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "character_notes": list(self.character_notes),
            "memories": [memory.to_dict() for memory in self.memories],
            "active": self.active,
            "deactivated_reason": self.deactivated_reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Persona:
        return cls(
            id=str(data.get("id") or ""),
            name=str(data.get("name") or "Unnamed persona"),
            description=str(data.get("description") or ""),
            character_notes=[str(note) for note in data.get("character_notes") or []],
            memories=[
                MemoryEntry.from_dict(memory) for memory in data.get("memories") or []
            ],
            active=bool(data.get("active", True)),
            deactivated_reason=str(data.get("deactivated_reason") or ""),
        )


@dataclass
class ChatSession:
    """One saved conversation: system prompt, character notes, messages, memories.

    Scene-mode chats additionally carry a conversation mode, the Narrator's
    scene system prompt, and the persona cast (see :mod:`kudos.core.scene`).
    """

    title: str
    system_prompt: str
    character_notes: list[str] = field(default_factory=list)
    messages: list[Message] = field(default_factory=list)
    memories: list[MemoryEntry] = field(default_factory=list)
    chat_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    preset_name: str = "Custom"
    mode: str = MODE_CHAT
    """MODE_CHAT for 1:1 chats, MODE_SCENE for multi-persona scenes."""
    scene_prompt: str = ""
    """Main scene system prompt (Narrator direction) for MODE_SCENE chats."""
    personas: list[Persona] = field(default_factory=list)
    """The scene's cast; membership (active/inactive) is scene state."""
    interruption_facts: list[str] = field(default_factory=list)
    """In-world facts recorded when the user stopped a scene mid-generation.

    Each entry is one forceful interruption; the Narrator reads them and
    reacts in-world (e.g. the user steps between two personas to break up a
    fight). Persisted with the chat so reloads preserve them.
    """

    def touch(self) -> None:
        self.updated_at = _now()

    def record_interruption(self, fact: str) -> None:
        cleaned = fact.strip()
        if cleaned:
            # Every stop is a distinct in-world event; keep them all, newest
            # last (the Narrator prompt shows the most recent ones).
            self.interruption_facts.append(cleaned)
            self.touch()

    def add_character_note(self, note: str) -> None:
        cleaned = note.strip()
        if cleaned and cleaned not in self.character_notes:
            self.character_notes.append(cleaned)
            self.touch()

    def is_scene(self) -> bool:
        return self.mode == MODE_SCENE

    def persona_by_id(self, persona_id: str) -> Persona | None:
        for persona in self.personas:
            if persona.id == persona_id:
                return persona
        return None

    def find_persona_by_name(self, name: str) -> Persona | None:
        wanted = name.strip().lower()
        if not wanted:
            return None
        for persona in self.personas:
            if persona.name.strip().lower() == wanted:
                return persona
        return None

    def add_persona(self, name: str, description: str = "") -> Persona:
        """Create a persona with a stable id; the cast never shrinks."""
        existing = {persona.id for persona in self.personas}
        persona = Persona(
            id=make_persona_id(name, existing),
            name=name.strip(),
            description=description.strip(),
        )
        self.personas.append(persona)
        self.touch()
        return persona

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
            "mode": self.mode,
            "scene_prompt": self.scene_prompt,
            "personas": [persona.to_dict() for persona in self.personas],
            "interruption_facts": list(self.interruption_facts),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChatSession:
        mode = str(data.get("mode") or MODE_CHAT)
        if mode not in (MODE_CHAT, MODE_SCENE):
            mode = MODE_CHAT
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
            mode=mode,
            scene_prompt=str(data.get("scene_prompt") or ""),
            personas=[Persona.from_dict(p) for p in data.get("personas") or []],
            interruption_facts=[
                str(fact) for fact in data.get("interruption_facts") or []
            ],
        )