"""Scene mode: the Narrator directs a cast of Personas via tool calls.

A Scene chat keeps the 1:1 chat engine intact and adds an orchestration loop
on top of it (:class:`SceneEngine`):

- The **Narrator** is the assistant: it describes the scene and decides who
  acts. It triggers personas one at a time through ``trigger_persona`` tool
  calls, optionally with extra direction ("make an excuse and leave"). The
  Narrator never speaks or acts for personas; it invokes them.
- The engine **waits for each triggered persona's output** and feeds it back
  as the tool result, so the Narrator continues from what they said. A persona
  may refuse to comment (it replies with the ``[silent]`` marker); that is
  intended behaviour, not an error.
- Cast management tools (``create_persona`` / ``list_personas`` /
  ``deactivate_persona`` / ``reactivate_persona``) let the Narrator grow and
  prune the scene. Personas are **never deleted**: deactivation only flips
  their ``active`` flag; memories and character notes survive.
- **Butt-ins**: user messages queued while generation runs are guaranteed to
  be the Narrator's next input (delivered at the next round boundary).
- **Stop**: a graceful in-world interruption. Partial output is kept, an
  interruption fact is recorded on the session (persisted across reloads),
  and the Narrator reacts to it in-world on the next turn.

Attribution: a persona's utterance is stored as the ``trigger_persona`` tool
result with ``speaker=<persona id>`` (stable across reloads; the transcript
renders it as ``persona:kevin``). The Narrator's own text carries no speaker.
"""

from __future__ import annotations

from typing import Any

from kudos.core.engine import ChatEngine, EventCallback, apply_entry_operation
from kudos.core.session import (
    ENTRY_LABELS,
    ChatSession,
    Message,
    Persona,
    ToolCall,
    ToolEvent,
    format_entries_section,
)
from kudos.llm.client import OpenAICompatibleClient
from kudos.llm.events import (
    ContentDelta,
    PersonaRefused,
    ReasoningDelta,
    ToolActivity,
    ToolCallDelta,
    TurnDone,
)
from kudos.llm.tools import (
    ENTRY_TOOLS,
    TOOL_CREATE_ENTRY,
    TOOL_CREATE_PERSONA,
    TOOL_DEACTIVATE_PERSONA,
    TOOL_DELETE_ENTRY,
    TOOL_EDIT_ENTRY,
    TOOL_LIST_PERSONAS,
    TOOL_REACTIVATE_PERSONA,
    TOOL_TRIGGER_PERSONA,
    execute_tool,
    persona_tool_schemas,
    tool_schemas,
)

SILENCE_MARKER = "[silent]"
"""The exact reply a persona uses to refuse to comment on the moment."""

MAX_SCENE_ROUNDS = 8
"""Safety bound on Narrator rounds within one user turn (defensive cap)."""

MAX_PERSONA_TOOL_ROUNDS = 3
"""Safety bound on tool-call rounds within one persona response."""

INTERRUPTION_FACT = "The user forcefully stopped the scene mid-generation."
"""The in-world fact recorded whenever the user presses Stop mid-generation."""

DEFAULT_NARRATOR_PROMPT = """You are the Narrator of a multi-persona roleplay scene.

Keep your narration spare and grounded: describe the surroundings, events, and
consequences of the scene, and leave room for the personas and the user to act.
The user is a participant who acts only through their own messages; never speak,
think, feel, choose, or act for them. Personas speak and act only through their
own replies - never write their words, thoughts, feelings, or actions into your
narration. When a persona should act or react, trigger them instead of narrating
it yourself."""

NARRATOR_INSTRUCTIONS = """## How to run the scene

- **Strict boundaries (no puppeteering):** Narrate only the world—setting, sensory details, events, and consequences. Never write a persona's dialogue, internal monologue, feelings, or actions; their agency exists solely in `trigger_persona` replies. Never choose, speak, feel, or act for the user. Do not quote, recap, or paraphrase what personas or the user just said—show the *impact* instead. Keep narration lean: set the stage briefly, then let the personas and the user carry the scene.
- **Trust the personas:** Triggering a persona without `direction` is the default. Let them react from their own personality, impulses, and knowledge, and build from whatever they choose to do. Do not steer them toward an outcome just to keep a plan moving.
- **Direction is a rare tool:** Pass `direction` only when the plot requires a specific piece of information a persona could not otherwise know, or when the story needs to influence a character's course of action (e.g., "make an excuse and leave"). Never add direction to ordinary conversation or interactive exchanges—let the persona respond freely instead. When you do pass direction, give only situational pressure or intent, never lines or choreography.
- **Turn-taking & pacing:** Call `trigger_persona` as often as the moment needs—one at a time, or several in one turn when multiple personas would react. Prefer letting personas take beats over narrating for them, but avoid long persona-only exchanges; once a hook, tension peak, or question lands on the user, yield rather than running long NPC-only debates.
- **Building on replies:** Treat each `trigger_persona` result as canonical. Ground the next beat in what changed in the room, then decide whether another active persona should react or the floor belongs to the user.
- **Silence is valid:** If a persona returns `[silent]`, do not invent a response or re-trigger them just to fill air. If all active personas are silent, advance the scene briefly and hand the turn to the user.
- **Cast discipline:** Only `trigger_persona` on `ACTIVE` personas from the cast. Do not create personas for nameless background extras unless they step into an active role. Before calling `create_persona`, check `list_personas` to avoid duplicates (including `DEACTIVATED` characters, who should be restored with `reactivate_persona` to preserve history). Never delete personas; exit them with `deactivate_persona` and an in-world reason.
- **Continuity & memory:** Record durable facts, not fleeting moods or play-by-play transcripts. Split stores clearly: `kind="character_note"` holds facts that affect a character/persona (personality, preferences, relationships, backstory, motivations, fears); `kind="memory"` holds everything else (plans, shared world/story state, promises, secrets, injuries, facts the user asked to remember). Never write the same fact to both. Use `list_entries` to discover existing titles, then `create_entry` for new facts, `edit_entry` to correct stale content, and `delete_entry` to remove obsolete entries. In a scene, pass `persona_id` to scope an entry to a persona; omit it for shared chat-level knowledge. Triggered personas record their own personal notes and memories, so do not duplicate what a persona just saved; use chat-level memories for shared world state.
- **User interrupts:** If a user message arrives mid-exchange, treat it as an immediate in-world action. Resolve its consequences first—do not ignore it, speak for the user, or replay stale pre-interrupt plans.
- **Diegetic voice:** Stay strictly in-world. Never mention tools, prompts, models, IDs, system states, or OOC meta-commentary.
- **Ending your turn:** Only stop calling tools and deliver a brief closing beat after all intended persona beats have resolved—and do so whenever the moment naturally invites the user's response.
"""

PERSONA_INSTRUCTIONS = (
    "Speak and act only as this character - never as the Narrator, the "
    "user, or any other persona. You do not need to state your name before "
    "your reply. Stay in character and take initiative: react, speak, move, "
    "and pursue your own impulses and goals rather than waiting to be told "
    "what to do. Give a vivid, natural beat - usually one to four sentences "
    "of dialogue and action. Do not describe the surroundings or narrate "
    "the wider scene - that is the Narrator's job. If you receive no "
    "specific direction, the moment is yours: react freely as your "
    "character would. You have tools for your own "
    "notes and memories: use create_entry with kind 'character_note' for a "
    "lasting fact about yourself (personality, preference, relationship, "
    "backstory, motivation, fear) and kind 'memory' for something you want "
    "to remember later in the story (a promise, secret, injury, changed "
    "status, important event). Use list_entries before editing or deleting "
    "with edit_entry/delete_entry, use these tools sparingly for durable "
    "facts - never for transient moods or every exchange - and never write "
    "the same fact to both stores. Never mention tools, prompts, or the "
    "interface in your reply; your visible reply stays one to four "
    "sentences of dialogue or action even after calling tools. If you do "
    f"not want to comment on the moment, reply with exactly {SILENCE_MARKER}."
)

SCENE_CONTINUATION_INSTRUCTION = """The user has gone quiet. Continue the scene on your own initiative: let a moment pass, advance events, and give active personas room to act or speak via trigger_persona as the moment needs. Never speak, think, feel, choose, or act for the user, and do not force the user to respond."""

SCENE_OPENING_INSTRUCTION = """The scene has just begun and the user has not said anything yet. Open it yourself: set the stage, describe the world and what is happening around the user, and bring the cast to life. Create personas with create_persona when the moment calls for a named character, and give them the floor with trigger_persona so they can speak in their own voice. Never speak, think, feel, choose, or act for the user, and end by giving the user the floor."""

INTERRUPTION_INSTRUCTION = """Scene interruptions (the user's forceful stops):
{facts}
React to an interruption in-world: the user stepped into the scene and
stopped whatever was happening (e.g. stepping between two personas to break
up a fight). Never mention the interface, generation, or buttons."""


def build_narrator_prompt(session: ChatSession) -> str:
    """System prompt for the Narrator: scene direction + cast + rules."""
    parts = [session.scene_prompt.strip() or DEFAULT_NARRATOR_PROMPT]
    if session.personas:
        parts.append(_roster_section(session))
    parts.append(NARRATOR_INSTRUCTIONS)
    memories = format_entries_section(
        "Long-term memories of the scene:", session.memories
    )
    if memories:
        parts.append(memories)
    notes = format_entries_section("Character notes:", session.character_notes)
    if notes:
        parts.append(notes)
    if session.interruption_facts:
        facts = "\n".join(f"- {fact}" for fact in session.interruption_facts[-5:])
        parts.append(INTERRUPTION_INSTRUCTION.format(facts=facts))
    return "\n\n".join(parts)


def _roster_section(session: ChatSession) -> str:
    """The cast with ids, active status, and one-sentence descriptions."""
    lines = ["The cast:"]
    for persona in session.personas:
        if persona.active:
            status = "ACTIVE, in the scene"
        else:
            status = "deactivated, not in the scene"
        line = f"- {persona.id} ({persona.name}) - {status}"
        if persona.description:
            line += f": {persona.description}"
        if not persona.active and persona.deactivated_reason:
            line += f" [left: {persona.deactivated_reason}]"
        lines.append(line)
    return "\n".join(lines)


def format_roster(session: ChatSession) -> str:
    """Human/tool-facing roster used by the list_personas tool result."""
    return _roster_section(session)


def build_persona_prompt(session: ChatSession, persona: Persona) -> str:
    """System prompt for one persona: who they are and how to behave."""
    parts = [
        f"You are {persona.name}, a character in a roleplay scene. "
        "Stay in character at all times."
    ]
    if persona.description:
        parts.append(f"About you: {persona.description}")
    notes = format_entries_section(
        "Your character notes:", persona.character_notes
    )
    if notes:
        parts.append(notes)
    memories = format_entries_section("Your memories:", persona.memories)
    if memories:
        parts.append(memories)
    if session.interruption_facts:
        facts = "\n".join(f"- {fact}" for fact in session.interruption_facts[-5:])
        parts.append(
            "Recent scene events:\n" + facts + "\n(An interruption means the "
            "user stepped into the scene and stopped what was happening.)"
        )
    parts.append(
        PERSONA_INSTRUCTIONS
    )
    return "\n\n".join(parts)
def build_persona_messages(
    session: ChatSession, persona: Persona, direction: str
) -> list[dict[str, Any]]:
    """Context for one persona round: who they are + what happened so far.

    The persona sees the transcript with every speaker labelled (Narrator and
    other personas), then the Narrator's direction for this moment. Tool
    plumbing messages from the Narrator's rounds are omitted; the persona's
    own past utterances are included (they live in ``trigger_persona`` tool
    results attributed by speaker).
    """
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": build_persona_prompt(session, persona)}
    ]
    for message in session.messages:
        if message.role == "user":
            if message.content:
                messages.append({"role": "user", "content": message.content})
        elif message.role == "assistant":
            if message.content:
                messages.append(
                    {"role": "assistant", "content": f"Narrator: {message.content}"}
                )
        elif message.role == "tool" and message.speaker == persona.id:
            # This persona's own past utterance (from an earlier trigger).
            messages.append({"role": "assistant", "content": message.content})
    guidance = direction.strip()
    if guidance:
        cue = f"[Narrator direction] {guidance}"
    else:
        cue = (
            "[No direction given] React freely and naturally as your "
            "character to what is happening."
        )
    messages.append({"role": "user", "content": cue})
    return messages


class SceneEngine(ChatEngine):
    """Scene-mode engine: the Narrator orchestrates personas until the user
    gets the floor.

    Adds three controls on top of :class:`ChatEngine`:

    - :meth:`queue_message` - butt in while generation runs; the queued text
      becomes the Narrator's next input, guaranteed.
    - :meth:`stop` - graceful in-world interruption: partial output is kept,
      an interruption fact is recorded, and the turn ends cleanly (no
      rollback, unlike task cancellation).
    """

    def __init__(
        self,
        client: OpenAICompatibleClient,
        session: ChatSession,
        message_threshold: int | object = 35,
        compaction_window: int = 6,
    ):
        super().__init__(client, session, message_threshold, compaction_window)
        self._interrupt_queue: list[str] = []
        self._stop_requested = False

    # -- public controls ------------------------------------------------------

    def queue_message(self, text: str) -> None:
        """Queue a user butt-in for the Narrator's next input."""
        cleaned = text.strip()
        if cleaned:
            self._interrupt_queue.append(cleaned)

    @property
    def has_queued_messages(self) -> bool:
        return bool(self._interrupt_queue)

    def stop(self) -> None:
        """Request a graceful stop of the running generation.

        The loop notices between streamed events, keeps any partial output,
        records the in-world interruption fact, and ends the turn. Queued
        butt-ins are dropped: Stop means "halt everything".
        """
        self._stop_requested = True
        self._interrupt_queue.clear()

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested

    CONTINUATION_INSTRUCTION = SCENE_CONTINUATION_INSTRUCTION
    OPENING_INSTRUCTION = SCENE_OPENING_INSTRUCTION

    # -- context ---------------------------------------------------------------

    def _system_prompt(self) -> str:
        """The Narrator's system prompt: scene direction + cast + rules."""
        prompt = build_narrator_prompt(self.session)
        if self._continuation_prompt:
            prompt = f"{prompt}\n\n{self._continuation_prompt}"
        return prompt

    # -- scene turn loop --------------------------------------------------------

    async def _tool_loop(self, on_event: EventCallback) -> str:
        self._stop_requested = False
        reply = ""
        for _round in range(MAX_SCENE_ROUNDS):
            if self._stop_requested:
                return await self._finish_stop(on_event, reply)
            # Butt-ins queued during the previous round are the Narrator's
            # next input, guaranteed (no exceptions).
            self._flush_interrupts()
            messages = self._build_messages()
            content_parts, calls, stopped = await self._stream(
                messages, tools=tool_schemas(), speaker=None, on_event=on_event
            )
            reply = "".join(content_parts).strip()
            if stopped:
                if reply:
                    self.session.messages.append(Message("assistant", reply))
                    self.session.touch()
                return await self._finish_stop(on_event, reply)
            if not calls:
                self.session.messages.append(Message("assistant", reply))
                self.session.touch()
                if self._interrupt_queue:
                    # The user butt in while the Narrator was wrapping up;
                    # deliver it and give the Narrator one more round.
                    continue
                await on_event(TurnDone(reply))
                return reply
            self.session.messages.append(Message("assistant", reply, tool_calls=calls))
            for call in calls:
                await self._run_scene_tool(call, on_event)
        # Round cap exhausted; ask once more without tools so the turn ends.
        if self._stop_requested:
            return await self._finish_stop(on_event, reply)
        messages = self._build_messages()
        fallback = (await self.client.complete(messages)).strip()
        self.session.messages.append(Message("assistant", fallback))
        self.session.touch()
        await on_event(TurnDone(fallback))
        return fallback

    async def _stream(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None,
        speaker: str | None,
        on_event: EventCallback,
    ) -> tuple[list[str], list[ToolCall], bool]:
        """Consume one streamed round; returns (content parts, tool calls, stopped).

        Events are re-emitted with the `speaker` attribution so the UI can
        tell Narrator narration from persona speech. A pending Stop is
        noticed between events: the stream is closed early and `stopped`
        comes back True.
        """
        content_parts: list[str] = []
        pending: dict[int, dict[str, Any]] = {}
        stopped = False
        stream = self.client.stream(messages, tools=tools)
        try:
            async for event in stream:
                if self._stop_requested:
                    stopped = True
                    break
                if isinstance(event, ReasoningDelta):
                    await on_event(ReasoningDelta(event.text, speaker=speaker))
                elif isinstance(event, ContentDelta):
                    content_parts.append(event.text)
                    await on_event(ContentDelta(event.text, speaker=speaker))
                elif isinstance(event, ToolCallDelta):
                    slot = pending.setdefault(
                        event.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if event.call_id:
                        slot["id"] = event.call_id
                    if event.name:
                        slot["name"] = event.name
                    slot["arguments"] += event.arguments
        finally:
            await stream.aclose()
        calls = [
            ToolCall(
                id=slot["id"] or f"call_{index}",
                name=slot["name"],
                arguments=slot["arguments"],
            )
            for index, slot in sorted(pending.items())
            if slot["name"]
        ]
        return content_parts, calls, stopped

    def _flush_interrupts(self) -> None:
        """Append queued butt-ins to the transcript as user messages."""
        if not self._interrupt_queue:
            return
        queued, self._interrupt_queue = self._interrupt_queue, []
        for text in queued:
            self.session.messages.append(Message("user", text))
        self.session.touch()

    async def _finish_stop(self, on_event: EventCallback, partial_reply: str) -> str:
        """Record the interruption fact and end the turn cleanly.

        Callers record any partial reply themselves before calling this, so
        nothing is appended here (no double-append of the Narrator's text).
        """
        self.session.record_interruption(INTERRUPTION_FACT)
        await on_event(TurnDone(partial_reply))
        return partial_reply

    # -- tool execution ---------------------------------------------------------

    async def _run_scene_tool(self, call: ToolCall, on_event: EventCallback) -> None:
        """Execute one Narrator tool call, applying scene side effects."""
        if self._stop_requested:
            # Keep the history protocol-valid: every tool call gets a result.
            self.session.messages.append(
                Message(
                    "tool",
                    "Skipped: the user stopped the scene.",
                    tool_call_id=call.id,
                )
            )
            return
        if call.name == TOOL_TRIGGER_PERSONA:
            await self._run_trigger(call, on_event)
            return
        result = execute_tool(call.name, call.arguments)
        if not result.ok:
            result_text = f"Error: {result.message}"
        else:
            override = self._apply_tool_effect(call.name, result.data or {})
            result_text = override or result.message
        await on_event(
            ToolActivity(
                name=call.name,
                call_id=call.id,
                arguments=call.arguments,
                result=result_text,
            )
        )
        self.session.messages.append(
            Message("tool", result_text, tool_call_id=call.id)
        )

    def _apply_tool_effect(
        self, name: str, data: dict[str, Any]
    ) -> str | None:
        """Apply one non-trigger tool's side effects.

        Returns ``result_text_override`` when the default tool message should
        be replaced with scene-aware text (``None`` keeps it). Memory writes
        are reported through their :class:`ToolActivity` entry only.
        """
        if name in ENTRY_TOOLS:
            raw_persona = str(data.get("persona_id") or "").strip()
            if raw_persona:
                persona = self._resolve_persona(raw_persona)
                if persona is None:
                    return (
                        f"Error: No persona '{raw_persona}'. "
                        "Use list_personas to see the cast."
                    )
                store: Any = persona
            else:
                store = self.session
            result_text = apply_entry_operation(store, name, data)
            if not result_text.startswith("Error:"):
                self.session.touch()
            return result_text
        if name == TOOL_LIST_PERSONAS:
            if not self.session.personas:
                return "The cast is empty. Use create_persona to add someone."
            return format_roster(self.session)
        if name == TOOL_CREATE_PERSONA:
            persona = self.session.add_persona(
                str(data.get("name", "")), str(data.get("description", ""))
            )
            data["persona_id"] = persona.id
            return (
                f"Created persona '{persona.name}' (id: {persona.id}). "
                "They are active in the scene."
            )
        if name == TOOL_DEACTIVATE_PERSONA:
            persona = self._resolve_persona(data.get("persona_id"))
            if persona is None:
                return (
                    f"Error: No persona '{data.get('persona_id')}'. "
                    "Use list_personas to see the cast."
                )
            if not persona.active:
                return (
                    f"{persona.name} was already deactivated. They keep their "
                    "memories and can be reactivated."
                )
            persona.active = False
            persona.deactivated_reason = str(data.get("reason", ""))
            self.session.touch()
            reason = persona.deactivated_reason or "no reason given"
            return (
                f"{persona.name} is now deactivated ({reason}). They are out "
                "of the scene but keep their memories and character notes; "
                "reactivate_persona brings them back."
            )
        if name == TOOL_REACTIVATE_PERSONA:
            persona = self._resolve_persona(data.get("persona_id"))
            if persona is None:
                return (
                    f"Error: No persona '{data.get('persona_id')}'. "
                    "Use list_personas to see the cast."
                )
            if persona.active:
                return f"{persona.name} is already active in the scene."
            persona.active = True
            persona.deactivated_reason = ""
            self.session.touch()
            return f"{persona.name} is back in the scene and active."
        return None

    async def _run_trigger(self, call: ToolCall, on_event: EventCallback) -> None:
        """Run one trigger_persona call: validate, stream the persona, record."""
        result = execute_tool(call.name, call.arguments)
        if not result.ok:
            await self._record_tool_result(
                call, f"Error: {result.message}", speaker=None, on_event=on_event
            )
            return
        persona_id = str((result.data or {}).get("persona_id", ""))
        direction = str((result.data or {}).get("direction", ""))
        persona = self.session.persona_by_id(persona_id)
        if persona is None:
            persona = self.session.find_persona_by_name(persona_id)
        if persona is None:
            await self._record_tool_result(
                call,
                f"Error: No persona '{persona_id}'. Use list_personas to see the cast.",
                speaker=None,
                on_event=on_event,
            )
            return
        if not persona.active:
            reason = persona.deactivated_reason or "left the scene"
            await self._record_tool_result(
                call,
                f"Error: {persona.name} is not in the scene (deactivated: {reason}). "
                "Use reactivate_persona to bring them back.",
                speaker=None,
                on_event=on_event,
            )
            return
        # The entry appears before the persona speaks so live streaming and
        # reload rendering show the same order (entry, then persona block).
        # The result is speaker-attributed (the utterance), so the collapsed
        # entry carries no result text; the transcript renders the utterance
        # as the persona's own block.
        await on_event(
            ToolActivity(
                name=call.name,
                call_id=call.id,
                arguments=call.arguments,
                result="",
            )
        )
        # The persona speaks now; the Narrator waits for this output.
        utterance, stopped, tool_events = await self._persona_round(
            persona, direction, on_event
        )
        if stopped:
            speaker = persona.id if utterance.strip() else None
            text = utterance.strip() or "The user forcefully stopped the scene."
        elif not utterance.strip() or utterance.strip().lower() == SILENCE_MARKER:
            # Refusal is intended behaviour: the persona stays silent.
            speaker = persona.id
            text = SILENCE_MARKER
            await on_event(PersonaRefused(persona.id, persona.name))
        else:
            speaker = persona.id
            text = utterance.strip()
        self.session.messages.append(
            Message(
                "tool",
                text,
                tool_call_id=call.id,
                speaker=speaker,
                tool_events=tool_events,
            )
        )
        self.session.touch()

    async def _persona_round(
        self, persona: Persona, direction: str, on_event: EventCallback
    ) -> tuple[str, bool, list[ToolEvent]]:
        """Run one persona's bounded tool loop; returns (text, stopped, events)."""
        messages = build_persona_messages(self.session, persona, direction)
        tool_events: list[ToolEvent] = []
        last_content = ""
        for _round in range(MAX_PERSONA_TOOL_ROUNDS):
            if self._stop_requested:
                return last_content, True, tool_events
            content_parts, calls, stopped = await self._stream(
                messages,
                tools=persona_tool_schemas(),
                speaker=persona.id,
                on_event=on_event,
            )
            content = "".join(content_parts).strip()
            if stopped or self._stop_requested:
                return content or last_content, True, tool_events
            if not calls:
                return content, False, tool_events
            if content:
                last_content = content
            messages.append(
                {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": [call.to_dict() for call in calls],
                }
            )
            for call in calls:
                if self._stop_requested:
                    return content, True, tool_events
                tool_event = await self._run_persona_tool(persona, call, on_event)
                tool_events.append(tool_event)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": tool_event.result,
                    }
                )
                if self._stop_requested:
                    return content, True, tool_events
        # Tool-round cap reached: ask once more with tools disabled so the
        # persona always ends with a visible utterance (or [silent]).
        content_parts, _calls, stopped = await self._stream(
            messages, tools=None, speaker=persona.id, on_event=on_event
        )
        content = "".join(content_parts).strip()
        if stopped or self._stop_requested:
            return content or last_content, True, tool_events
        return content, False, tool_events

    async def _run_persona_tool(
        self, persona: Persona, call: ToolCall, on_event: EventCallback
    ) -> ToolEvent:
        """Execute one persona tool call, bound strictly to *persona*'s stores."""
        result_text, changed = self._apply_persona_tool(persona, call)
        if changed:
            self.session.touch()
        await on_event(
            ToolActivity(
                name=call.name,
                call_id=call.id,
                arguments=call.arguments,
                result=result_text,
                speaker=persona.id,
            )
        )
        return ToolEvent(
            name=call.name,
            call_id=call.id,
            arguments=call.arguments,
            result=result_text,
        )

    def _apply_persona_tool(self, persona: Persona, call: ToolCall) -> tuple[str, bool]:
        """Apply one persona tool call; ignore any persona_id argument."""
        if call.name not in ENTRY_TOOLS:
            return f"Error: Unknown or unavailable tool: {call.name}", False
        result = execute_tool(call.name, call.arguments)
        if not result.ok:
            return f"Error: {result.message}", False
        data = result.data or {}
        if call.name == TOOL_CREATE_ENTRY:
            kind = str(data.get("kind") or "")
            content = str(data.get("content") or "")
            existing = next(
                (
                    entry
                    for entry in persona.entries_for_kind(kind)
                    if entry.content == content
                ),
                None,
            )
            if existing is not None:
                label = ENTRY_LABELS.get(kind, "entry")
                return (
                    f"Error: Already recorded in {label} '{existing.title}'. "
                    "Use edit_entry to update it.",
                    False,
                )
        result_text = apply_entry_operation(persona, call.name, data)
        changed = (
            call.name in (TOOL_CREATE_ENTRY, TOOL_EDIT_ENTRY, TOOL_DELETE_ENTRY)
            and not result_text.startswith("Error:")
        )
        return result_text, changed

    async def _record_tool_result(
        self,
        call: ToolCall,
        text: str,
        *,
        speaker: str | None,
        on_event: EventCallback,
    ) -> None:
        """Append the tool result message and emit its activity event.

        For triggers whose result is speaker-attributed (the utterance or the
        silence marker), the activity carries an empty result: the transcript
        renders that text as the persona's own block, so the collapsed tool
        entry shows only the arguments - live and on reload alike.
        """
        activity_result = "" if speaker else text
        await on_event(
            ToolActivity(
                name=call.name,
                call_id=call.id,
                arguments=call.arguments,
                result=activity_result,
            )
        )
        self.session.messages.append(
            Message("tool", text, tool_call_id=call.id, speaker=speaker)
        )
        self.session.touch()

    def _resolve_persona(self, reference: Any) -> Persona | None:
        """Find a persona by stable id, falling back to a case-insensitive name."""
        text = str(reference or "").strip()
        if not text:
            return None
        persona = self.session.persona_by_id(text)
        if persona is None:
            persona = self.session.find_persona_by_name(text)
        return persona