"""Chat engine: builds context, runs the tool-aware turn loop, summarizes memory.

The engine is UI-free. It receives a user message and an async event callback,
and drives the LLM client until the assistant's turn is complete (possibly
through several tool-call rounds). Interrupting the turn truncates the session
back to its pre-turn state.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from kudos.config import (
    DEFAULT_COMPACTION_WINDOW,
    DEFAULT_MESSAGE_THRESHOLD,
    parse_compaction_window,
    parse_message_threshold,
)
from kudos.core.session import (
    ENTRY_KIND_CHARACTER_NOTE,
    ENTRY_KIND_MEMORY,
    ENTRY_LABELS,
    ChatSession,
    EntryError,
    MemoryEntry,
    Message,
    ToolCall,
    format_entries_section,
    format_entry_line,
    unique_title,
)
from kudos.llm.client import OpenAICompatibleClient
from kudos.llm.events import (
    ContentDelta,
    MemorySaved,
    PersonaRefused,
    ReasoningDelta,
    ToolActivity,
    ToolCallDelta,
    TurnDone,
)
from kudos.llm.tools import (
    ENTRY_TOOLS,
    TOOL_CREATE_ENTRY,
    TOOL_DELETE_ENTRY,
    TOOL_EDIT_ENTRY,
    TOOL_LIST_ENTRIES,
    execute_tool,
    tool_schemas,
)

EngineEvent = (
    ReasoningDelta | ContentDelta | ToolActivity | MemorySaved | TurnDone | PersonaRefused
)
EventCallback = Callable[[EngineEvent], Awaitable[None]]

# Max sentences the summarizer may use per memory entry.
SUMMARY_SENTENCE_LIMIT = 3
# Title prefix for memories created by automatic summarization.
SUMMARY_TITLE = "Conversation summary"
# Safety bound on consecutive tool-call rounds within one turn.
MAX_TOOL_ROUNDS = 4

CONTINUATION_INSTRUCTION = """The user has gone quiet. Continue the conversation on your own initiative: advance the topic, add a thought, or move the moment forward naturally. Never speak or act for the user, and do not force a reply with a direct question."""

OPENING_INSTRUCTION = """The conversation has just begun and the user has not said anything yet. Open it yourself: greet the user or set the scene naturally, and end by giving them the floor. Never speak, think, feel, choose, or act for the user."""

SUMMARY_INSTRUCTION = """Compress the older conversation below into durable long-term memory.
Keep only facts, preferences, decisions, relationships, and important story state.
Use no more than {limit} concise sentences. Do not add facts.
Output only the memory summary.

Conversation:
{transcript}"""


def apply_entry_operation(
    store: Any, name: str, data: dict[str, Any]
) -> str:
    """Apply one validated structured-entry tool call to *store*.

    ``store`` is a :class:`ChatSession` or :class:`Persona` (both implement
    :class:`EntryStoreMixin`). Returns the tool result text shown on the tool
    entry and sent back to the model; failures start with ``"Error:"``.
    """
    kind = str(data.get("kind") or "")
    label = ENTRY_LABELS.get(kind, "entry")
    try:
        if name == TOOL_LIST_ENTRIES:
            entries = store.list_entries(kind)
            if not entries:
                return f"No {label} entries."
            lines = [f"{label.capitalize()} entries:"]
            lines.extend(format_entry_line(entry) for entry in entries)
            return "\n".join(lines)
        if name == TOOL_CREATE_ENTRY:
            entry = store.create_entry(
                kind, str(data.get("title") or ""), str(data.get("content") or "")
            )
            return f"Created {label} '{entry.title}'."
        if name == TOOL_EDIT_ENTRY:
            entry = store.edit_entry(
                kind, str(data.get("title") or ""), str(data.get("content") or "")
            )
            return f"Updated {label} '{entry.title}'."
        if name == TOOL_DELETE_ENTRY:
            entry = store.delete_entry(kind, str(data.get("title") or ""))
            return f"Deleted {label} '{entry.title}'."
    except EntryError as error:
        return f"Error: {error}"
    return f"Error: Unknown entry operation: {name}"


class ChatEngine:
    """Owns one chat session and turns user input into assistant replies."""

    def __init__(
        self,
        client: OpenAICompatibleClient,
        session: ChatSession,
        message_threshold: int | object = DEFAULT_MESSAGE_THRESHOLD,
        compaction_window: int = DEFAULT_COMPACTION_WINDOW,
    ):
        # Accept a Settings-like object as the third positional argument too.
        if hasattr(message_threshold, "message_threshold"):
            settings = message_threshold
            message_threshold = getattr(settings, "message_threshold")
            compaction_window = getattr(settings, "compaction_window")
        self.client = client
        self.session = session
        self.message_threshold = parse_message_threshold(message_threshold)
        self.compaction_window = parse_compaction_window(compaction_window)
        # Temporary system-prompt addendum used by continue_turn().
        self._continuation_prompt: str | None = None

    async def send(self, user_input: str, on_event: EventCallback) -> str:
        """Run one full turn; returns the assistant's final reply."""
        resume_index = len(self.session.messages)
        self.session.messages.append(Message("user", user_input))
        try:
            await self._maybe_summarize(on_event)
            return await self._tool_loop(on_event)
        except asyncio.CancelledError:
            del self.session.messages[resume_index:]
            self.session.touch()
            raise

    async def continue_turn(self, on_event: EventCallback) -> str:
        """Run a turn without a user message (idle auto-continue).

        An ephemeral instruction is added to the system prompt so the model
        takes initiative on its own; nothing is persisted as a user message.
        """
        return await self._ephemeral_turn(self.CONTINUATION_INSTRUCTION, on_event)

    async def opening_turn(self, on_event: EventCallback) -> str:
        """Run the chat's opening turn without a user message (AI speaks first).

        An ephemeral instruction tells the model to open the conversation on
        its own initiative; nothing is persisted as a user message. A cancelled
        opening rolls the session back to its pre-opening state, exactly like
        an interrupted regular turn.
        """
        return await self._ephemeral_turn(self.OPENING_INSTRUCTION, on_event)

    async def _ephemeral_turn(
        self, instruction: str, on_event: EventCallback
    ) -> str:
        """Run one turn carrying *instruction* as an ephemeral system-prompt
        addendum; no user message is stored and cancellation rolls back."""
        resume_index = len(self.session.messages)
        previous = self._continuation_prompt
        self._continuation_prompt = instruction
        try:
            await self._maybe_summarize(on_event)
            return await self._tool_loop(on_event)
        except asyncio.CancelledError:
            del self.session.messages[resume_index:]
            self.session.touch()
            raise
        finally:
            self._continuation_prompt = previous

    CONTINUATION_INSTRUCTION = CONTINUATION_INSTRUCTION
    OPENING_INSTRUCTION = OPENING_INSTRUCTION

    # -- turn loop ---------------------------------------------------------

    async def _tool_loop(self, on_event: EventCallback) -> str:
        for _round in range(MAX_TOOL_ROUNDS):
            messages = self._build_messages()
            content_parts: list[str] = []
            reasoning_parts: list[str] = []
            pending: dict[int, dict[str, Any]] = {}

            async for event in self.client.stream(messages, tools=tool_schemas()):
                if isinstance(event, ReasoningDelta):
                    reasoning_parts.append(event.text)
                    await on_event(event)
                elif isinstance(event, ContentDelta):
                    content_parts.append(event.text)
                    await on_event(event)
                elif isinstance(event, ToolCallDelta):
                    slot = pending.setdefault(
                        event.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if event.call_id:
                        slot["id"] = event.call_id
                    if event.name:
                        slot["name"] = event.name
                    slot["arguments"] += event.arguments

            reply = "".join(content_parts).strip()
            if not pending:
                self.session.messages.append(Message("assistant", reply))
                self.session.touch()
                await on_event(TurnDone(reply))
                return reply

            calls = [
                ToolCall(
                    id=slot["id"] or f"call_{index}",
                    name=slot["name"],
                    arguments=slot["arguments"],
                )
                for index, slot in sorted(pending.items())
                if slot["name"]
            ]
            self.session.messages.append(Message("assistant", reply, tool_calls=calls))
            for call in calls:
                await self._run_tool(call, on_event)
        # Exhausted tool rounds; ask once more without tools so the turn ends.
        messages = self._build_messages()
        reply = (await self.client.complete(messages)).strip()
        self.session.messages.append(Message("assistant", reply))
        self.session.touch()
        await on_event(TurnDone(reply))
        return reply

    async def _run_tool(self, call: ToolCall, on_event: EventCallback) -> None:
        result = execute_tool(call.name, call.arguments)
        if not result.ok:
            result_text = f"Error: {result.message}"
        elif call.name in ENTRY_TOOLS:
            result_text = apply_entry_operation(
                self.session, call.name, result.data or {}
            )
            if not result_text.startswith("Error:"):
                self.session.touch()
        else:
            result_text = result.message
        await on_event(
            ToolActivity(
                name=call.name,
                call_id=call.id,
                arguments=call.arguments,
                result=result_text,
            )
        )
        self.session.messages.append(Message("tool", result_text, tool_call_id=call.id))

    # -- context building ----------------------------------------------------

    def _covered_indices(self) -> set[int]:
        return {
            index
            for memory in self.session.memories
            for index in memory.source_indices
        }

    def _active_messages(self) -> list[tuple[int, Message]]:
        """History messages not yet replaced by a summarized MemoryEntry."""
        covered = self._covered_indices()
        return [
            (index, message)
            for index, message in enumerate(self.session.messages)
            if index not in covered
        ]

    def _build_messages(self) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._system_prompt()}
        ]
        if self.message_threshold == 0:
            # Disabled: send the complete transcript, no trimming at all.
            history = list(self.session.messages)
        else:
            history = [message for _, message in self._active_messages()]
            if len(history) > self.message_threshold:
                history = history[-self.message_threshold:]
                history = self._trim_to_user_boundary(history)
        messages.extend(message.to_api_message() for message in history)
        return messages

    def _system_prompt(self) -> str:
        parts = [self.session.system_prompt.strip() or "You are a helpful AI companion."]
        notes = format_entries_section(
            "Character notes (durable facts about the character(s) you play):",
            self.session.character_notes,
        )
        if notes:
            parts.append(notes)
        memories = format_entries_section(
            "Long-term memories:", self.session.memories
        )
        if memories:
            parts.append(memories)
        if self._continuation_prompt:
            parts.append(self._continuation_prompt)
        return "\n\n".join(parts)

    @staticmethod
    def _trim_to_user_boundary(history: list[Message]) -> list[Message]:
        """Never start context with an orphaned tool result or tool-call message."""
        while history and (
            history[0].role == "tool"
            or (history[0].role == "assistant" and history[0].tool_calls)
        ):
            history = history[1:]
        return history

    # -- auto-summarization --------------------------------------------------

    async def _maybe_summarize(self, on_event: EventCallback) -> None:
        if self.message_threshold == 0:
            return
        active = self._active_messages()
        if len(active) <= self.message_threshold:
            return
        # Never fold the newest message (the user's current input) into memory
        # before the model has answered it.
        sources = [index for index, _ in active[:-1]]
        if not sources:
            return
        chunk = sources[: self.compaction_window]
        by_index = {index: message for index, message in active}
        transcript = "\n".join(
            f"{by_index[index].role}: {by_index[index].content}" for index in chunk
        )
        instruction = SUMMARY_INSTRUCTION.format(
            limit=SUMMARY_SENTENCE_LIMIT, transcript=transcript
        )
        try:
            summary = (
                await self.client.complete([{"role": "system", "content": instruction}])
            ).strip()
        except Exception:
            # Summarization is best-effort; a failure must not break the turn.
            return
        if not summary or any(memory.content == summary for memory in self.session.memories):
            return
        title = unique_title(
            SUMMARY_TITLE, [memory.title for memory in self.session.memories]
        )
        self.session.memories.append(
            MemoryEntry(summary, source_indices=chunk, title=title)
        )
        self.session.touch()
        await on_event(MemorySaved(summary))


def create_engine(
    client: OpenAICompatibleClient,
    session: ChatSession,
    settings: object | None = None,
    *,
    message_threshold: int | None = None,
    compaction_window: int | None = None,
) -> ChatEngine:
    """Build the engine matching a session's conversation mode.

    1:1 chats get the plain :class:`ChatEngine`; Scene chats get the
    :class:`~kudos.core.scene.SceneEngine` that orchestrates the narrator and
    the persona cast. Imported lazily to avoid a circular import.
    """
    if settings is not None:
        message_threshold = getattr(
            settings, "message_threshold", DEFAULT_MESSAGE_THRESHOLD
        )
        compaction_window = getattr(
            settings, "compaction_window", DEFAULT_COMPACTION_WINDOW
        )
    threshold = parse_message_threshold(
        DEFAULT_MESSAGE_THRESHOLD if message_threshold is None else message_threshold
    )
    window = parse_compaction_window(
        DEFAULT_COMPACTION_WINDOW if compaction_window is None else compaction_window
    )
    if session.is_scene():
        from kudos.core.scene import SceneEngine

        return SceneEngine(client, session, threshold, window)
    return ChatEngine(client, session, threshold, window)