"""Session domain model: messages, tool calls, memories, personas, and the chat session."""

from __future__ import annotations

import copy
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

MODE_CHAT = "chat"
"""One-on-one conversation: a single persona/assistant talking to the user."""

MODE_SCENE = "scene"
"""Multi-persona scene: a Narrator directs personas via tool calls."""

ENTRY_KIND_CHARACTER_NOTE = "character_note"
ENTRY_KIND_MEMORY = "memory"
ENTRY_KINDS = (ENTRY_KIND_CHARACTER_NOTE, ENTRY_KIND_MEMORY)

ENTRY_LABELS = {
    ENTRY_KIND_CHARACTER_NOTE: "character note",
    ENTRY_KIND_MEMORY: "memory",
}


class EntryError(ValueError):
    """A structured note/memory operation failed (e.g. duplicate title)."""


def normalize_title(title: Any) -> str:
    """Trim a title and collapse internal whitespace; case is preserved."""
    return " ".join(str(title or "").split())


def normalize_content(content: Any) -> str:
    """Trim leading/trailing whitespace from entry content."""
    return str(content or "").strip()


def title_key(title: str) -> str:
    """Comparison key for titles: normalized whitespace + case-insensitive."""
    return normalize_title(title).casefold()


def derive_title(
    content: str, fallback: str = "Entry", index: int | None = None
) -> str:
    """Derive a readable title from legacy content that has no title."""
    cleaned = normalize_title(content)
    if cleaned:
        if len(cleaned) > 48:
            cleaned = cleaned[:48].rstrip() + "..."
        return cleaned
    if index is not None:
        return f"{fallback} {index}"
    return fallback


def unique_title(base: str, taken_titles: list[str]) -> str:
    """Return *base* (or a numbered variant) not present in *taken_titles*."""
    cleaned = normalize_title(base) or "Entry"
    taken = {title_key(title) for title in taken_titles}
    candidate = cleaned
    counter = 2
    while title_key(candidate) in taken:
        candidate = f"{cleaned} ({counter})"
        counter += 1
    return candidate


@dataclass(frozen=True)
class TranscriptEntry:
    """One rewindable visible transcript message.

    ``index`` is the message's position in ``ChatSession.messages`` (needed by
    rewind/fork); ``preview`` is a single-line excerpt for the picker.
    Hidden tool plumbing (tool results without a speaker) is not listed.
    """

    index: int
    role: str
    speaker: str | None
    preview: str


def transcript_entries(
    messages: list[Message], *, preview_limit: int = 80
) -> list[TranscriptEntry]:
    """List visible, rewindable transcript messages in display order."""
    entries: list[TranscriptEntry] = []
    for index, message in enumerate(messages):
        text = ""
        speaker: str | None = None
        if message.role == "user":
            text = message.content
        elif message.role == "assistant":
            text = message.content
        elif message.role == "tool" and message.speaker:
            text = message.content
            speaker = message.speaker
        else:
            continue
        cleaned = " ".join(text.split())
        if not cleaned:
            continue
        if len(cleaned) > preview_limit:
            cleaned = cleaned[: max(0, preview_limit - 3)].rstrip() + "..."
        entries.append(
            TranscriptEntry(
                index=index,
                role=message.role,
                speaker=speaker,
                preview=cleaned,
            )
        )
    return entries


@dataclass
class RewindResult:
    """Summary of a rewind/fork truncation (also used for confirmation UI)."""

    removed_messages: int
    removed_memories: int
    cut_index: int
    restored_user_text: str | None = None


def _owner_assistant_index(messages: list[Message], tool_index: int) -> int | None:
    """Index of the nearest preceding assistant tool-call owner of a result."""
    tool_message = messages[tool_index]
    for index in range(tool_index - 1, -1, -1):
        message = messages[index]
        if message.role == "assistant" and message.tool_calls:
            if any(call.id == tool_message.tool_call_id for call in message.tool_calls):
                return index
    return None


def safe_rewind_cut(
    messages: list[Message], target_index: int, *, include_target: bool = True
) -> int:
    """Exclusive cut index that never splits an assistant tool-call group."""
    if not 0 <= target_index < len(messages):
        raise ValueError("Rewind target is out of range.")
    cut = target_index + (1 if include_target else 0)
    cut = max(0, min(cut, len(messages)))
    while cut > 0:
        last = messages[cut - 1]
        if last.role == "assistant" and last.tool_calls:
            # Its tool results lie after the cut; drop the call too.
            cut -= 1
            continue
        if last.role == "tool":
            owner_index = _owner_assistant_index(messages, cut - 1)
            if owner_index is None:
                # Orphan tool result without a call: drop it.
                cut -= 1
                continue
            owner = messages[owner_index]
            required = {call.id for call in owner.tool_calls or []}
            kept_ids = {
                message.tool_call_id
                for message in messages[owner_index + 1 : cut]
                if message.role == "tool"
            }
            if not required.issubset(kept_ids):
                cut = owner_index
                continue
        break
    return cut


def _sanitize_history(messages: list[Message]) -> list[Message]:
    """Drop orphan tool results and incomplete assistant tool-call groups."""
    cleaned: list[Message] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.role == "assistant" and message.tool_calls:
            end = index + 1
            while end < len(messages) and messages[end].role == "tool":
                end += 1
            results = messages[index + 1 : end]
            required = {call.id for call in message.tool_calls}
            if all(any(result.tool_call_id == call_id for result in results) for call_id in required):
                cleaned.append(message)
                cleaned.extend(
                    result for result in results if result.tool_call_id in required
                )
            index = end
            continue
        if message.role == "tool":
            # Orphan result (no contiguous owning assistant call).
            index += 1
            continue
        cleaned.append(message)
        index += 1
    return cleaned


def _rewind_plan(
    messages: list[Message],
    memories: list[MemoryEntry],
    target_index: int,
    *,
    include_target: bool,
) -> tuple[list[Message], list[MemoryEntry], RewindResult]:
    if not 0 <= target_index < len(messages):
        raise ValueError("Rewind target is out of range.")
    target = messages[target_index]
    if not (
        target.role in ("user", "assistant")
        or (target.role == "tool" and target.speaker)
    ):
        raise ValueError("That message cannot be a rewind target.")
    cut = safe_rewind_cut(messages, target_index, include_target=include_target)
    kept = _sanitize_history(messages[:cut])
    restored: str | None = None
    if kept and kept[-1].role == "user":
        restored = kept.pop().content
    new_length = len(kept)
    kept_memories: list[MemoryEntry] = []
    removed_memories = 0
    for memory in memories:
        if any(index >= new_length for index in memory.source_indices):
            removed_memories += 1
        else:
            kept_memories.append(memory)
    result = RewindResult(
        removed_messages=len(messages) - new_length,
        removed_memories=removed_memories,
        cut_index=new_length,
        restored_user_text=restored,
    )
    return kept, kept_memories, result


def format_entry_line(entry: Any) -> str:
    return f"- {entry.title}: {entry.content}"


def format_entries_section(heading: str, entries: list[Any]) -> str:
    """Render titled entries under a heading (empty string when no entries)."""
    if not entries:
        return ""
    return heading + "\n" + "\n".join(format_entry_line(entry) for entry in entries)


def _unique_entry_titles(entries: list[Any], fallback: str) -> list[Any]:
    """Ensure every loaded entry has a distinct, non-empty title."""
    taken: list[str] = []
    for index, entry in enumerate(entries, start=1):
        base = normalize_title(getattr(entry, "title", "")) or derive_title(
            getattr(entry, "content", ""), fallback, index
        )
        entry.title = unique_title(base, taken)
        taken.append(entry.title)
    return entries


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
class ToolEvent:
    """Lightweight record of one tool call executed during a persona round.

    Persisted on the trigger result message so a reloaded Scene transcript can
    reconstruct the same collapsed tool entries in the same order before the
    persona's utterance. It is metadata only: ``Message.to_api_message()``
    never sends it to the LLM.
    """

    name: str
    call_id: str = ""
    arguments: str = ""
    result: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "call_id": self.call_id,
            "arguments": self.arguments,
            "result": self.result,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolEvent:
        return cls(
            name=str(data.get("name") or data.get("tool") or ""),
            call_id=str(data.get("call_id") or data.get("id") or ""),
            arguments=str(data.get("arguments") or ""),
            result=str(data.get("result") or ""),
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

    `tool_events` optionally records tool calls a Scene persona made to its own
    note/memory stores during its round. It is rendered in the transcript on
    reload and is deliberately excluded from API request messages.
    """

    role: str
    content: str = ""
    tool_calls: list[ToolCall] | None = None
    tool_call_id: str | None = None
    speaker: str | None = None
    tool_events: list[ToolEvent] = field(default_factory=list)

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
        if self.tool_events:
            data["tool_events"] = [event.to_dict() for event in self.tool_events]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Message:
        raw_calls = data.get("tool_calls") or None
        tool_calls = (
            [ToolCall.from_dict(call) for call in raw_calls] if raw_calls else None
        )
        raw_events = data.get("tool_events") or []
        tool_events = (
            [
                ToolEvent.from_dict(event)
                for event in raw_events
                if isinstance(event, dict)
            ]
            if isinstance(raw_events, list)
            else []
        )
        speaker = data.get("speaker")
        return cls(
            role=str(data.get("role", "user")),
            content=str(data.get("content") or ""),
            tool_calls=tool_calls,
            tool_call_id=data.get("tool_call_id"),
            speaker=str(speaker) if speaker else None,
            tool_events=tool_events,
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
class CharacterNote:
    """One titled, durable fact about a character/persona."""

    title: str
    content: str

    def __post_init__(self) -> None:
        self.content = normalize_content(self.content)
        self.title = normalize_title(self.title) or derive_title(
            self.content, "Note"
        )

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "content": self.content}

    @classmethod
    def from_dict(cls, data: Any) -> CharacterNote:
        if isinstance(data, str):
            # Legacy character_notes entries were bare strings.
            return cls(title=derive_title(data, "Note"), content=data)
        if not isinstance(data, dict):
            return cls(title="Note", content="")
        content = str(data.get("content") or data.get("note") or "")
        title = data.get("title")
        return cls(
            title=str(title or "") or derive_title(content, "Note"),
            content=content,
        )


@dataclass
class MemoryEntry:
    """A titled long-term memory (auto-summarized or explicitly stored)."""

    content: str
    source_indices: list[int] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    title: str = ""

    def __post_init__(self) -> None:
        self.content = normalize_content(self.content)
        self.title = normalize_title(self.title) or derive_title(
            self.content, "Memory"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "content": self.content,
            "source_indices": list(self.source_indices),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Any) -> MemoryEntry:
        if isinstance(data, str):
            data = {"content": data}
        if not isinstance(data, dict):
            return cls(content="")
        indices: list[int] = []
        for raw_index in data.get("source_indices") or []:
            try:
                indices.append(int(raw_index))
            except (TypeError, ValueError):
                continue
        content = str(data.get("content") or "")
        title = data.get("title")
        return cls(
            content=content,
            source_indices=indices,
            created_at=str(data.get("created_at") or _now()),
            title=str(title or "") or derive_title(content, "Memory"),
        )


class EntryStoreMixin:
    """Shared list/create/edit/delete operations for titled entries.

    Used by both :class:`ChatSession` (chat-level stores) and
    :class:`Persona` (persona-scoped stores). Operations are keyed by kind +
    title; titles are trimmed, whitespace-collapsed, and matched
    case-insensitively. Content is trimmed and must be non-empty.
    """

    character_notes: list[CharacterNote]
    memories: list[MemoryEntry]

    def entries_for_kind(self, kind: str) -> list[Any]:
        if kind == ENTRY_KIND_CHARACTER_NOTE:
            return self.character_notes
        if kind == ENTRY_KIND_MEMORY:
            return self.memories
        raise EntryError(
            f"Invalid kind '{kind}'. Use 'character_note' or 'memory'."
        )

    def list_entries(self, kind: str) -> list[Any]:
        return list(self.entries_for_kind(kind))

    def find_entry(self, kind: str, title: str) -> Any | None:
        entries = self.entries_for_kind(kind)
        wanted = title_key(title)
        if not wanted:
            return None
        for entry in entries:
            if title_key(entry.title) == wanted:
                return entry
        return None

    def create_entry(self, kind: str, title: str, content: str) -> Any:
        entries = self.entries_for_kind(kind)
        clean_title = normalize_title(title)
        clean_content = normalize_content(content)
        label = ENTRY_LABELS[kind]
        if not clean_title:
            raise EntryError("Missing required argument: title.")
        if not clean_content:
            raise EntryError("Missing required argument: content.")
        if any(title_key(entry.title) == title_key(clean_title) for entry in entries):
            raise EntryError(
                f"A {label} titled '{clean_title}' already exists. "
                "Use edit_entry to change it instead."
            )
        if kind == ENTRY_KIND_MEMORY:
            entry: Any = MemoryEntry(content=clean_content, title=clean_title)
        else:
            entry = CharacterNote(title=clean_title, content=clean_content)
        entries.append(entry)
        return entry

    def edit_entry(self, kind: str, title: str, content: str) -> Any:
        entry = self.find_entry(kind, title)
        if entry is None:
            raise EntryError(self._missing_entry_message(kind, title))
        clean_content = normalize_content(content)
        if not clean_content:
            raise EntryError("Missing required argument: content.")
        entry.content = clean_content
        return entry

    def delete_entry(self, kind: str, title: str) -> Any:
        entry = self.find_entry(kind, title)
        if entry is None:
            raise EntryError(self._missing_entry_message(kind, title))
        self.entries_for_kind(kind).remove(entry)
        return entry

    @staticmethod
    def _missing_entry_message(kind: str, title: str) -> str:
        label = ENTRY_LABELS.get(kind, "entry")
        clean = normalize_title(title)
        return (
            f"No {label} titled '{clean}'. "
            "Use list_entries to see available titles."
        )


def _parse_character_notes(raw: Any) -> list[CharacterNote]:
    if not isinstance(raw, list):
        return []
    notes = []
    for index, item in enumerate(raw, start=1):
        note = CharacterNote.from_dict(item)
        legacy = isinstance(item, str) or (
            isinstance(item, dict) and not normalize_title(item.get("title", ""))
        )
        if legacy:
            note.title = f"Note {index}"
        if note.content:
            notes.append(note)
    return _unique_entry_titles(notes, "Note")


def _parse_memories(raw: Any) -> list[MemoryEntry]:
    if not isinstance(raw, list):
        return []
    memories = []
    for index, item in enumerate(raw, start=1):
        memory = MemoryEntry.from_dict(item)
        legacy = isinstance(item, str) or (
            isinstance(item, dict) and not normalize_title(item.get("title", ""))
        )
        if legacy:
            memory.title = f"Memory {index}"
        if memory.content:
            memories.append(memory)
    return _unique_entry_titles(memories, "Memory")


@dataclass
class Persona(EntryStoreMixin):
    """A character in a Scene-mode chat.

    Personas are never deleted by being written out of the scene: leaving the
    scene only flips `active` to False. Their character notes and memories
    survive deactivation so a returning persona is the same person.
    """

    id: str
    name: str
    description: str = ""
    """One-sentence description shown by the list_personas tool."""
    character_notes: list[CharacterNote] = field(default_factory=list)
    memories: list[MemoryEntry] = field(default_factory=list)
    active: bool = True
    deactivated_reason: str = ""
    """In-story reason recorded when the persona was deactivated."""

    def add_character_note(
        self, note: str, *, title: str | None = None
    ) -> CharacterNote | None:
        """Convenience helper for adding a note by content (dedupes content)."""
        cleaned = normalize_content(note)
        if not cleaned:
            return None
        if any(existing.content == cleaned for existing in self.character_notes):
            return None
        chosen = (
            normalize_title(title)
            if title
            else f"Note {len(self.character_notes) + 1}"
        )
        chosen = unique_title(
            chosen, [existing.title for existing in self.character_notes]
        )
        entry = CharacterNote(title=chosen, content=cleaned)
        self.character_notes.append(entry)
        return entry

    def add_memory(self, memory: MemoryEntry) -> bool:
        """Add a memory, deduping identical content; returns whether added."""
        if not memory.content:
            return False
        if any(existing.content == memory.content for existing in self.memories):
            return False
        memory.title = unique_title(
            memory.title or derive_title(memory.content, "Memory"),
            [existing.title for existing in self.memories],
        )
        self.memories.append(memory)
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "character_notes": [note.to_dict() for note in self.character_notes],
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
            character_notes=_parse_character_notes(data.get("character_notes")),
            memories=_parse_memories(data.get("memories")),
            active=bool(data.get("active", True)),
            deactivated_reason=str(data.get("deactivated_reason") or ""),
        )


@dataclass
class ChatSession(EntryStoreMixin):
    """One saved conversation: system prompt, character notes, messages, memories.

    Scene-mode chats additionally carry a conversation mode, the Narrator's
    scene system prompt, and the persona cast (see :mod:`kudos.core.scene`).
    """

    title: str
    system_prompt: str
    character_notes: list[CharacterNote] = field(default_factory=list)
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

    def preview_rewind(
        self, target_index: int, *, include_target: bool = True
    ) -> RewindResult:
        """Describe a rewind/fork without mutating the session."""
        _messages, _memories, result = _rewind_plan(
            self.messages,
            self.memories,
            target_index,
            include_target=include_target,
        )
        return result

    def truncate_at(
        self, target_index: int, *, include_target: bool = True
    ) -> RewindResult:
        """Destructively rewind the transcript to *target_index*.

        Keeps the target message unless it is a user message (or the cut
        leaves a trailing user message): that message is popped from history
        and returned as ``restored_user_text`` so the UI can prefill it.
        Auto-summary memories covering removed indices are pruned; durable
        notes, persona stores, and interruption facts are preserved.
        """
        messages, memories, result = _rewind_plan(
            self.messages,
            self.memories,
            target_index,
            include_target=include_target,
        )
        self.messages = messages
        self.memories = memories
        self.touch()
        return result

    def fork_at(
        self,
        target_index: int,
        *,
        include_target: bool = True,
        taken_titles: list[str] | None = None,
    ) -> tuple[ChatSession, RewindResult]:
        """Return a truncated deep-copied chat (new id) plus its rewind info.

        The original session is never mutated. The fork's title becomes
        ``<title> (fork)``, deduplicated against *taken_titles*.
        """
        fork = copy.deepcopy(self)
        fork.chat_id = uuid.uuid4().hex
        fork.created_at = _now()
        fork.updated_at = fork.created_at
        base = normalize_title(self.title) or "Untitled chat"
        taken_keys = {title_key(title) for title in (taken_titles or [])}
        candidate = f"{base} (fork)"
        counter = 2
        while title_key(candidate) in taken_keys:
            candidate = f"{base} (fork {counter})"
            counter += 1
        fork.title = candidate
        result = fork.truncate_at(target_index, include_target=include_target)
        return fork, result

    def add_character_note(
        self, note: str, *, title: str | None = None
    ) -> CharacterNote | None:
        """Convenience helper for adding a note by content (dedupes content)."""
        cleaned = normalize_content(note)
        if not cleaned:
            return None
        if any(existing.content == cleaned for existing in self.character_notes):
            return None
        chosen = (
            normalize_title(title)
            if title
            else f"Note {len(self.character_notes) + 1}"
        )
        chosen = unique_title(
            chosen, [existing.title for existing in self.character_notes]
        )
        entry = CharacterNote(title=chosen, content=cleaned)
        self.character_notes.append(entry)
        self.touch()
        return entry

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
            "character_notes": [note.to_dict() for note in self.character_notes],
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
            character_notes=_parse_character_notes(data.get("character_notes")),
            messages=[Message.from_dict(m) for m in data.get("messages") or []],
            memories=_parse_memories(data.get("memories")),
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