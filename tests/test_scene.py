"""Scene-mode engine tests: narrator orchestration, cast tools, butt-ins, stops."""

from __future__ import annotations

import json
import re

from kudos.core.engine import ChatEngine, create_engine
from kudos.core.scene import (
    DEFAULT_NARRATOR_PROMPT,
    INTERRUPTION_FACT,
    MAX_PERSONA_TOOL_ROUNDS,
    MAX_SCENE_ROUNDS,
    NARRATOR_INSTRUCTIONS,
    PERSONA_INSTRUCTIONS,
    SILENCE_MARKER,
    SceneEngine,
    build_narrator_prompt,
    build_persona_messages,
    build_persona_prompt,
)
from kudos.core.session import MODE_CHAT, MODE_SCENE, ChatSession, MemoryEntry, Message
from kudos.core.storage import ChatStorage
from kudos.llm.tools import ENTRY_TOOLS
from kudos.llm.events import (
    ContentDelta,
    MemorySaved,
    PersonaRefused,
    ToolActivity,
    ToolCallDelta,
    TurnDone,
)
from tests.conftest import EventCollector, FakeClient


def make_scene_session() -> ChatSession:
    """A scene session with one persona (Kevin) already in the cast."""
    session = ChatSession(title="Scene", system_prompt="", mode=MODE_SCENE)
    session.add_persona("Kevin", "A nervous accountant.")
    return session


def trigger_delta(call_id: str, persona_id: str, direction: str = "", index: int = 0):
    """One complete ToolCallDelta for a trigger_persona call."""
    arguments = {"persona_id": persona_id}
    if direction:
        arguments["direction"] = direction
    return ToolCallDelta(
        index=index, call_id=call_id, name="trigger_persona", arguments=json.dumps(arguments)
    )


def tool_delta(call_id: str, name: str, arguments: dict, index: int = 0):
    """One complete ToolCallDelta for an arbitrary tool."""
    return ToolCallDelta(
        index=index, call_id=call_id, name=name, arguments=json.dumps(arguments)
    )


def stop_after_first_content(engine: SceneEngine):
    """An event callback that presses Stop after the first ContentDelta.

    Stands in for the user hitting Stop mid-stream: the engine notices between
    streamed events, closes the stream, and ends the turn gracefully.
    """
    collector = EventCollector()
    state = {"stopped": False}

    async def callback(event) -> None:
        await collector(event)
        if not state["stopped"] and isinstance(event, ContentDelta):
            state["stopped"] = True
            engine.stop()

    return callback, collector


# -- orchestration --------------------------------------------------------------


async def test_narrator_triggers_persona_and_continues_from_them():
    client = FakeClient()
    # Narrator round 1: a line plus a trigger with direction.
    client.queue_stream(
        [ContentDelta("Kevin steps forward."), trigger_delta("call_1", "kevin", "greet the room")]
    )
    # The persona speaks now; the Narrator waits for this output.
    client.queue_stream([ContentDelta("Hello everyone.")])
    # Narrator continues from what Kevin said and ends the turn.
    client.queue_stream([ContentDelta("The room settles.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Start the scene.", collector)

    assert reply == "The room settles."
    roles = [message.role for message in session.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]
    trigger_message = session.messages[1]
    assert trigger_message.tool_calls[0].name == "trigger_persona"
    result = session.messages[2]
    assert result.tool_call_id == "call_1"
    assert result.speaker == "kevin"
    assert result.content == "Hello everyone."
    assert session.messages[3].content == "The room settles."

    # The trigger entry appears before the persona speaks, with the result
    # empty (the utterance is speaker-attributed, not entry text).
    activities = collector.of_type(ToolActivity)
    assert [activity.name for activity in activities] == ["trigger_persona"]
    assert activities[0].result == ""
    assert collector.events.index(activities[0]) < next(
        i for i, e in enumerate(collector.events)
        if isinstance(e, ContentDelta) and e.speaker == "kevin"
    )
    # Persona deltas carry the speaker; Narrator deltas do not.
    persona_deltas = [e for e in collector.events if isinstance(e, ContentDelta) and e.speaker]
    assert [delta.text for delta in persona_deltas] == ["Hello everyone."]
    assert collector.of_type(PersonaRefused) == []
    assert collector.of_type(TurnDone)[0].reply == "The room settles."


async def test_turn_ends_when_the_user_gets_the_floor():
    client = FakeClient()
    client.queue_stream([ContentDelta("What do you do?")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Go", collector)

    assert reply == "What do you do?"
    assert session.messages[-1].content == "What do you do?"
    assert len(collector.of_type(TurnDone)) == 1
    # Persona rounds only happen for triggers; none here.
    assert len(client.calls) == 1


async def test_persona_can_refuse_to_comment():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream([ContentDelta(SILENCE_MARKER)])
    client.queue_stream([ContentDelta("Kevin says nothing.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Go", collector)

    assert reply == "Kevin says nothing."
    # Refusal is recorded (speaker-attributed) so the Narrator learns of it.
    result = next(m for m in session.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == SILENCE_MARKER
    refusal = collector.of_type(PersonaRefused)
    assert len(refusal) == 1
    assert refusal[0].persona_id == "kevin"
    assert refusal[0].name == "Kevin"


async def test_same_persona_can_be_triggered_twice():
    client = FakeClient()
    client.queue_stream(
        [
            trigger_delta("call_1", "kevin", "answer the first question"),
            trigger_delta("call_2", "kevin", "answer the second question", index=1),
        ]
    )
    client.queue_stream([ContentDelta("First answer.")])
    client.queue_stream([ContentDelta("Second answer.")])
    client.queue_stream([ContentDelta("Both answered.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Go", collector)

    assert reply == "Both answered."
    results = [m for m in session.messages if m.role == "tool"]
    assert [r.tool_call_id for r in results] == ["call_1", "call_2"]
    assert all(r.speaker == "kevin" for r in results)
    assert [r.content for r in results] == ["First answer.", "Second answer."]
    # Each trigger ran its own persona round with speaker attribution.
    persona_rounds = [
        e for e in collector.events if isinstance(e, ContentDelta) and e.speaker == "kevin"
    ]
    assert [e.text for e in persona_rounds] == ["First answer.", "Second answer."]
    assert collector.of_type(PersonaRefused) == []


async def test_trigger_of_unknown_persona_records_error_without_a_round():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "nobody")])
    client.queue_stream([ContentDelta("No such person.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    result = next(m for m in session.messages if m.role == "tool")
    assert result.speaker is None
    assert "No persona 'nobody'" in result.content
    # Only the two Narrator rounds were streamed; no persona round ran.
    assert len(client.calls) == 2


# -- cast management --------------------------------------------------------------


async def test_narrator_creates_and_lists_personas():
    client = FakeClient()
    client.queue_stream(
        [
            tool_delta("call_1", "create_persona", {"name": "Maya", "description": "A journalist."}),
            tool_delta("call_2", "list_personas", {}, index=1),
        ]
    )
    client.queue_stream([ContentDelta("The cast is set.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    maya = session.persona_by_id("maya")
    assert maya is not None
    assert maya.name == "Maya"
    assert maya.description == "A journalist."
    assert maya.active
    create_result, list_result = (m.content for m in session.messages if m.role == "tool")
    assert "Created persona 'Maya'" in create_result
    # The roster shows both personas with ids, status, and descriptions.
    assert "kevin (Kevin)" in list_result and "ACTIVE" in list_result
    assert "maya (Maya)" in list_result and "A journalist." in list_result
    assert collector.of_type(MemorySaved) == []


async def test_narrator_structured_entry_tools_scope_to_persona_or_session():
    client = FakeClient()
    client.queue_stream(
        [
            tool_delta(
                "call_1",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": "Debt",
                    "content": "Kevin owes the firm money.",
                    "persona_id": "kevin",
                },
            ),
            tool_delta(
                "call_2",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "World",
                    "content": "The dinner is at the rooftop.",
                },
                index=1,
            ),
            tool_delta(
                "call_3",
                "edit_entry",
                {
                    "kind": "character_note",
                    "title": "debt",
                    "content": "Kevin owes the firm a large sum.",
                    "persona_id": "kevin",
                },
                index=2,
            ),
            tool_delta(
                "call_4",
                "list_entries",
                {"kind": "character_note", "persona_id": "kevin"},
                index=3,
            ),
        ]
    )
    client.queue_stream([ContentDelta("The world settles.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    kevin = session.persona_by_id("kevin")
    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Debt", "Kevin owes the firm a large sum.")
    ]
    assert [(m.title, m.content) for m in session.memories] == [
        ("World", "The dinner is at the rooftop.")
    ]
    assert session.character_notes == []
    results = [m.content for m in session.messages if m.role == "tool"]
    assert results[0] == "Created character note 'Debt'."
    assert results[1] == "Created memory 'World'."
    assert results[2] == "Updated character note 'Debt'."
    assert "Debt: Kevin owes the firm a large sum." in results[3]
    # Entry writes are reported through ToolActivity only (no duplicate
    # MemorySaved system notice), for chat-level and persona-scoped entries.
    assert collector.of_type(MemorySaved) == []
    activities = collector.of_type(ToolActivity)
    assert [(a.name, a.result) for a in activities] == [
        ("create_entry", "Created character note 'Debt'."),
        ("create_entry", "Created memory 'World'."),
        ("edit_entry", "Updated character note 'Debt'."),
        ("list_entries", results[3]),
    ]
    prompt = build_persona_prompt(session, kevin)
    assert "- Debt: Kevin owes the firm a large sum." in prompt
    assert "- World: The dinner is at the rooftop." in build_narrator_prompt(session)


async def test_narrator_entry_tool_unknown_persona_is_an_error():
    client = FakeClient()
    client.queue_stream(
        [
            tool_delta(
                "call_1",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "Lost",
                    "content": "Should not be stored.",
                    "persona_id": "ghost",
                },
            )
        ]
    )
    client.queue_stream([ContentDelta("No such persona.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    assert session.memories == []
    assert session.character_notes == []
    result = next(m for m in session.messages if m.role == "tool")
    assert result.content.startswith("Error: No persona 'ghost'")
    activity = collector.of_type(ToolActivity)[0]
    assert activity.result == result.content


def test_persona_prompt_includes_titled_entries():
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    kevin.create_entry("character_note", "Allergy", "Allergic to shellfish.")
    kevin.create_entry("memory", "Report", "Lost the quarterly report.")

    prompt = build_persona_prompt(session, kevin)

    assert "Your character notes:\n- Allergy: Allergic to shellfish." in prompt
    assert "Your memories:\n- Report: Lost the quarterly report." in prompt


async def test_deactivate_and_reactivate_keep_memories_and_notes():
    client = FakeClient()
    client.queue_stream(
        [
            tool_delta("call_1", "deactivate_persona", {"persona_id": "kevin", "reason": "Heads home."}),
            tool_delta("call_2", "trigger_persona", {"persona_id": "kevin"}, index=1),
            tool_delta("call_3", "reactivate_persona", {"persona_id": "kevin"}, index=2),
        ]
    )
    client.queue_stream([ContentDelta("Kevin is back.")])
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    kevin.add_character_note("Owes the firm money.")
    kevin.add_memory(MemoryEntry("Signed the missing invoice."))
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    # Deactivation never deletes: memories, notes, and identity survive.
    # (The intermediate deactivated state is proven by the tool results below:
    # the trigger between deactivation and reactivation failed because Kevin
    # was out of the scene.)
    assert [n.content for n in kevin.character_notes] == ["Owes the firm money."]
    assert [m.content for m in kevin.memories] == ["Signed the missing invoice."]
    results = [m for m in session.messages if m.role == "tool"]
    assert "now deactivated" in results[0].content
    assert "Heads home." in results[0].content
    assert "not in the scene" in results[1].content
    assert "back in the scene and active" in results[2].content
    # Reactivation restores him, reason cleared, memories intact.
    assert kevin.active
    assert kevin.deactivated_reason == ""
    # Triggering a deactivated persona produced an error result, not a round.
    persona_rounds = [e for e in collector.events if isinstance(e, ContentDelta) and e.speaker]
    assert persona_rounds == []
    # Narrator rounds: the tool-call round + the final wrap-up.
    assert len(client.calls) == 2


async def test_narrator_prompt_exposes_the_cast_with_status():
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    kevin.active = False
    kevin.deactivated_reason = "Went home early."

    prompt = build_narrator_prompt(session)

    assert "kevin (Kevin)" in prompt
    assert "deactivated, not in the scene" in prompt
    assert "Went home early." in prompt
    assert "A nervous accountant." in prompt
    # An empty scene prompt falls back to the default direction, but the
    # shared instructions are always appended.
    assert DEFAULT_NARRATOR_PROMPT in prompt
    assert NARRATOR_INSTRUCTIONS in prompt
    session.scene_prompt = "A rooftop party in the rain."
    prompt = build_narrator_prompt(session)
    assert "rooftop party" in prompt
    assert DEFAULT_NARRATOR_PROMPT not in prompt
    assert NARRATOR_INSTRUCTIONS in prompt
    # An empty cast has no roster section but keeps the shared instructions.
    empty = ChatSession(title="Empty scene", system_prompt="", mode=MODE_SCENE)
    empty_prompt = build_narrator_prompt(empty)
    assert "The cast:" not in empty_prompt
    assert NARRATOR_INSTRUCTIONS in empty_prompt
    # Interruption facts are surfaced to the Narrator.
    session.record_interruption(INTERRUPTION_FACT)
    assert INTERRUPTION_FACT in build_narrator_prompt(session)


def test_shared_narrator_instructions_always_apply():
    """The shared instructions survive a custom scene prompt.

    The prompt's exact prose is intentionally not pinned: it is model
    guidance, not executable behaviour, and phrase-level assertions only fail
    on copy edits. Engine behaviour is covered by the orchestration tests.
    """
    session = make_scene_session()
    session.scene_prompt = "A rooftop party in the rain."

    prompt = build_narrator_prompt(session)

    assert "A rooftop party in the rain." in prompt
    assert NARRATOR_INSTRUCTIONS in prompt
    assert DEFAULT_NARRATOR_PROMPT not in prompt


def test_prompts_have_no_injected_indentation():
    """Prompt sections must not smuggle line breaks or indentation into text."""
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")

    for prompt in (
        build_narrator_prompt(session),
        build_persona_prompt(session, kevin),
    ):
        assert not re.search(r"\n[ \t]+\S", prompt)


async def test_persona_prompt_and_context():
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    kevin.add_character_note("Allergic to shellfish.")
    kevin.add_memory(MemoryEntry("Lost the quarterly report."))
    session.messages.extend(
        [
            # Narrator narration and another persona's utterance (not Kevin's).
            _assistant("The door opens."),
            _tool("call_0", "Maria: Hi.", speaker="maria"),
            # Kevin's own past utterance is included.
            _tool("call_1", "I brought wine.", speaker="kevin"),
        ]
    )

    prompt = build_persona_prompt(session, kevin)
    assert "You are Kevin" in prompt
    assert "A nervous accountant." in prompt
    assert "Allergic to shellfish." in prompt
    assert "Lost the quarterly report." in prompt
    assert SILENCE_MARKER in prompt
    # The shared persona instructions are always appended.
    assert PERSONA_INSTRUCTIONS in prompt

    messages = build_persona_messages(session, kevin, "make an excuse and leave")
    assert messages[0]["role"] == "system"
    assert {"role": "assistant", "content": "Narrator: The door opens."} in messages
    # Kevin's own past utterance is his voice; Maria's and tool plumbing are not.
    assert {"role": "assistant", "content": "I brought wine."} in messages
    assert not any("Maria" in str(m.get("content", "")) for m in messages)
    assert messages[-1] == {
        "role": "user",
        "content": "[Narrator direction] make an excuse and leave",
    }
    # No direction: the persona is explicitly left free to react.
    assert build_persona_messages(session, kevin, "")[-1]["content"] == (
        "[No direction given] React freely and naturally as your "
        "character to what is happening."
    )


def _assistant(content: str) -> Message:
    return Message("assistant", content)


def _tool(call_id: str, content: str, speaker: str | None) -> Message:
    return Message("tool", content, tool_call_id=call_id, speaker=speaker)


# -- persona self-notes and memories -------------------------------------------------


def _persona_schema_names(call: dict) -> list[str]:
    tools = call["tools"]
    assert tools is not None
    return [schema["function"]["name"] for schema in tools]


async def test_persona_records_own_entries_and_continues():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin", "explain yourself")])
    client.queue_stream(
        [
            tool_delta(
                "p1",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": "Debt",
                    "content": " Kevin owes the firm money. ",
                    "persona_id": "maria",
                },
            ),
            tool_delta(
                "p2",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "Promise",
                    "content": "Kevin promised to repay it.",
                    "persona_id": "kevin",
                },
                index=1,
            ),
        ]
    )
    client.queue_stream([ContentDelta("I owe them money.")])
    client.queue_stream([ContentDelta("Kevin admits the debt.")])
    session = make_scene_session()
    session.add_persona("Maria", "A rival.")
    session.updated_at = "2000-01-01T00:00:00+00:00"
    kevin = session.persona_by_id("kevin")
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Go", collector)

    assert reply == "Kevin admits the debt."
    # The persona's rounds were offered only its own structured entry tools,
    # with no persona_id parameter and no cast/Narrator tools.
    persona_call = client.calls[1]
    assert _persona_schema_names(persona_call) == list(ENTRY_TOOLS)
    for schema in persona_call["tools"]:
        assert "persona_id" not in schema["function"]["parameters"]["properties"]
    assert _persona_schema_names(client.calls[2]) == list(ENTRY_TOOLS)
    # The second persona round sees the tool results in its local context.
    second_messages = client.calls[2]["messages"]
    tool_contents = [
        m["content"] for m in second_messages if m.get("role") == "tool"
    ]
    assert "Created character note 'Debt'." in tool_contents
    assert "Created memory 'Promise'." in tool_contents
    # Entries land only on the active persona; persona_id is ignored.
    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Debt", "Kevin owes the firm money.")
    ]
    assert [(m.title, m.content) for m in kevin.memories] == [
        ("Promise", "Kevin promised to repay it.")
    ]
    assert session.character_notes == []
    assert session.memories == []
    maria = session.persona_by_id("maria")
    assert maria.character_notes == []
    assert maria.memories == []
    assert session.updated_at != "2000-01-01T00:00:00+00:00"
    # Internal persona tool rounds never enter the session transcript.
    assert [m.role for m in session.messages] == ["user", "assistant", "tool", "assistant"]
    result = next(m for m in session.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == "I owe them money."
    assert [
        (event.name, event.call_id, event.result) for event in result.tool_events
    ] == [
        ("create_entry", "p1", "Created character note 'Debt'."),
        ("create_entry", "p2", "Created memory 'Promise'."),
    ]
    # Persona-owned saves are not announced as chat-level MemorySaved events.
    assert collector.of_type(MemorySaved) == []
    activities = collector.of_type(ToolActivity)
    assert [activity.name for activity in activities] == [
        "trigger_persona",
        "create_entry",
        "create_entry",
    ]
    assert [activity.speaker for activity in activities] == [
        None,
        "kevin",
        "kevin",
    ]
    last_activity = max(
        index
        for index, event in enumerate(collector.events)
        if isinstance(event, ToolActivity)
    )
    speech = min(
        index
        for index, event in enumerate(collector.events)
        if isinstance(event, ContentDelta) and event.text == "I owe them money."
    )
    assert last_activity < speech


async def test_persona_can_list_edit_and_delete_own_entries():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream(
        [
            tool_delta("p1", "list_entries", {"kind": "character_note"}),
            tool_delta(
                "p2",
                "edit_entry",
                {
                    "kind": "character_note",
                    "title": " debt ",
                    "content": "Kevin owes the firm a large sum.",
                },
                index=1,
            ),
            tool_delta(
                "p3",
                "delete_entry",
                {"kind": "memory", "title": " promise "},
                index=2,
            ),
            tool_delta(
                "p4",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "New Promise",
                    "content": "Kevin will repay by Friday.",
                },
                index=3,
            ),
            tool_delta("p5", "list_entries", {"kind": "memory"}, index=4),
        ]
    )
    client.queue_stream([ContentDelta("I will fix this.")])
    client.queue_stream([ContentDelta("The room waits.")])
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    kevin.create_entry("character_note", "Debt", "Kevin owes the firm money.")
    kevin.create_entry("memory", "Promise", "Kevin promised to repay it.")
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    result = next(m for m in session.messages if m.role == "tool")
    assert [
        (event.name, event.result) for event in result.tool_events
    ] == [
        (
            "list_entries",
            "Character note entries:\n- Debt: Kevin owes the firm money.",
        ),
        ("edit_entry", "Updated character note 'Debt'."),
        ("delete_entry", "Deleted memory 'Promise'."),
        ("create_entry", "Created memory 'New Promise'."),
        (
            "list_entries",
            "Memory entries:\n- New Promise: Kevin will repay by Friday.",
        ),
    ]
    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Debt", "Kevin owes the firm a large sum.")
    ]
    assert [(m.title, m.content) for m in kevin.memories] == [
        ("New Promise", "Kevin will repay by Friday.")
    ]
    assert result.content == "I will fix this."
    assert collector.of_type(MemorySaved) == []


async def test_persona_cannot_write_other_persona_or_chat_stores():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream(
        [
            tool_delta(
                "p1",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": "Secret",
                    "content": "Kevin's own secret.",
                    "persona_id": "maria",
                },
            ),
            tool_delta(
                "p2",
                "edit_entry",
                {
                    "kind": "character_note",
                    "title": "Secret",
                    "content": "Kevin changed his own secret.",
                    "persona_id": "maria",
                },
                index=1,
            ),
            tool_delta(
                "p3",
                "delete_entry",
                {"kind": "character_note", "title": "Shared"},
                index=2,
            ),
            tool_delta(
                "p4",
                "edit_entry",
                {
                    "kind": "memory",
                    "title": "World",
                    "content": "Hacked world state.",
                },
                index=3,
            ),
            tool_delta(
                "p5",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "Plan",
                    "content": "Kevin's fake plan.",
                    "persona_id": "maria",
                },
                index=4,
            ),
            tool_delta(
                "p6",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "Ghost",
                    "content": "Unknown persona still binds to Kevin.",
                    "persona_id": "ghost",
                },
                index=5,
            ),
        ]
    )
    client.queue_stream([ContentDelta("I have my own version.")])
    client.queue_stream([ContentDelta("Kevin smiles.")])
    session = make_scene_session()
    session.add_persona("Maria", "A rival.")
    maria = session.persona_by_id("maria")
    maria.create_entry("character_note", "Secret", "Maria hides the ledger.")
    maria.create_entry("memory", "Plan", "Maria plans to leave.")
    session.create_entry("character_note", "Shared", "The manor is haunted.")
    session.create_entry("memory", "World", "The dinner is at the rooftop.")
    kevin = session.persona_by_id("kevin")
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    assert [(n.title, n.content) for n in maria.character_notes] == [
        ("Secret", "Maria hides the ledger.")
    ]
    assert [(m.title, m.content) for m in maria.memories] == [
        ("Plan", "Maria plans to leave.")
    ]
    assert [(n.title, n.content) for n in session.character_notes] == [
        ("Shared", "The manor is haunted.")
    ]
    assert [(m.title, m.content) for m in session.memories] == [
        ("World", "The dinner is at the rooftop.")
    ]
    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Secret", "Kevin changed his own secret.")
    ]
    assert [(m.title, m.content) for m in kevin.memories] == [
        ("Plan", "Kevin's fake plan."),
        ("Ghost", "Unknown persona still binds to Kevin."),
    ]
    results = [
        event.result
        for event in next(m for m in session.messages if m.role == "tool").tool_events
    ]
    assert results[0] == "Created character note 'Secret'."
    assert results[1] == "Updated character note 'Secret'."
    assert results[2].startswith("Error: No character note titled 'Shared'")
    assert results[3].startswith("Error: No memory titled 'World'")
    assert results[4] == "Created memory 'Plan'."
    assert results[5] == "Created memory 'Ghost'."


async def test_persona_tool_errors_duplicates_and_unknowns_are_safe():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream(
        [
            tool_delta(
                "p1",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": "Debt",
                    "content": "Owes the firm money.",
                },
            ),
            tool_delta(
                "p2",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": "Other title",
                    "content": "Owes the firm money.",
                },
                index=1,
            ),
            tool_delta(
                "p3",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": " debt ",
                    "content": "Different content.",
                },
                index=2,
            ),
            ToolCallDelta(
                index=3,
                call_id="p4",
                name="create_entry",
                arguments="{not json",
            ),
            tool_delta(
                "p5",
                "trigger_persona",
                {"persona_id": "kevin"},
                index=4,
            ),
            tool_delta("p6", "launch_missiles", {}, index=5),
            tool_delta(
                "p7",
                "edit_entry",
                {
                    "kind": "character_note",
                    "title": "Missing",
                    "content": "No such entry.",
                },
                index=6,
            ),
            tool_delta(
                "p8",
                "delete_entry",
                {"kind": "memory", "title": "Nope"},
                index=7,
            ),
            tool_delta(
                "p9",
                "create_entry",
                {
                    "kind": "journal",
                    "title": "Bad kind",
                    "content": "Should not store.",
                },
                index=8,
            ),
            tool_delta(
                "p10",
                "create_entry",
                {"kind": "memory", "title": "No content", "content": "   "},
                index=9,
            ),
        ]
    )
    client.queue_stream([ContentDelta("I remember what matters.")])
    client.queue_stream([ContentDelta("The room settles.")])
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Debt", "Owes the firm money.")
    ]
    assert kevin.memories == []
    result = next(m for m in session.messages if m.role == "tool")
    results = [event.result for event in result.tool_events]
    assert results[0] == "Created character note 'Debt'."
    assert (
        results[1]
        == "Error: Already recorded in character note 'Debt'. "
        "Use edit_entry to update it."
    )
    assert results[2].startswith(
        "Error: A character note titled 'debt' already exists."
    )
    assert results[3] == "Error: Invalid JSON arguments for tool call."
    assert results[4] == "Error: Unknown or unavailable tool: trigger_persona"
    assert results[5] == "Error: Unknown or unavailable tool: launch_missiles"
    assert results[6].startswith("Error: No character note titled 'Missing'")
    assert results[7].startswith("Error: No memory titled 'Nope'")
    assert results[8].startswith("Error: Invalid kind 'journal'")
    assert results[9] == "Error: Missing required argument: content."
    assert result.content == "I remember what matters."
    assert result.speaker == "kevin"
    # Only the trigger completed plus the final visible narrator round.
    roles = [m.role for m in session.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]
    activities = [
        activity
        for activity in collector.of_type(ToolActivity)
        if activity.speaker == "kevin"
    ]
    assert len(activities) == 10
    assert activities[1].result == results[1]
    assert collector.of_type(MemorySaved) == []


async def test_persona_silence_after_tool_calls_keeps_entries_and_refusal():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream(
        [
            tool_delta(
                "p1",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "Secret",
                    "content": "Kevin knows who took the ledger.",
                },
            )
        ]
    )
    client.queue_stream([ContentDelta(SILENCE_MARKER)])
    client.queue_stream([ContentDelta("Kevin stays quiet.")])
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    result = next(m for m in session.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == SILENCE_MARKER
    assert [event.result for event in result.tool_events] == [
        "Created memory 'Secret'."
    ]
    assert [(m.title, m.content) for m in kevin.memories] == [
        ("Secret", "Kevin knows who took the ledger.")
    ]
    refusal = collector.of_type(PersonaRefused)
    assert len(refusal) == 1
    assert refusal[0].persona_id == "kevin"


async def test_persona_tool_loop_cap_forces_toolless_final_utterance():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    for index in range(MAX_PERSONA_TOOL_ROUNDS):
        client.queue_stream(
            [
                tool_delta(
                    f"p{index}",
                    "create_entry",
                    {
                        "kind": "memory",
                        "title": f"Fact {index}",
                        "content": f"Remembered fact {index}.",
                    },
                )
            ]
        )
    client.queue_stream([ContentDelta("I have thought enough.")])
    client.queue_stream([ContentDelta("Kevin settles.")])
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    engine = SceneEngine(client, session)
    collector = EventCollector()

    await engine.send("Go", collector)

    assert [(m.title, m.content) for m in kevin.memories] == [
        (f"Fact {index}", f"Remembered fact {index}.")
        for index in range(MAX_PERSONA_TOOL_ROUNDS)
    ]
    # Narrator trigger + bounded tool rounds + one final toolless persona
    # round + final Narrator wrap-up.
    assert len(client.calls) == MAX_PERSONA_TOOL_ROUNDS + 3
    for call in client.calls[1 : 1 + MAX_PERSONA_TOOL_ROUNDS]:
        assert _persona_schema_names(call) == list(ENTRY_TOOLS)
    final_persona_call = client.calls[1 + MAX_PERSONA_TOOL_ROUNDS]
    assert final_persona_call["tools"] is None
    tool_messages = [
        m["content"]
        for m in final_persona_call["messages"]
        if m.get("role") == "tool"
    ]
    assert [f"Created memory 'Fact {index}'." for index in range(MAX_PERSONA_TOOL_ROUNDS)] == [
        item for item in tool_messages if item.startswith("Created memory")
    ]
    result = next(m for m in session.messages if m.role == "tool")
    assert result.content == "I have thought enough."
    assert len(result.tool_events) == MAX_PERSONA_TOOL_ROUNDS
    assert collector.of_type(TurnDone)[0].reply == "Kevin settles."


async def test_scene_round_trip_preserves_persona_tool_events(tmp_path):
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream(
        [
            tool_delta(
                "p1",
                "create_entry",
                {
                    "kind": "memory",
                    "title": "Promise",
                    "content": "Kevin promised to repay it.",
                },
            )
        ]
    )
    client.queue_stream([ContentDelta("I promise.")])
    client.queue_stream([ContentDelta("The scene settles.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()
    await engine.send("Go", collector)

    storage = ChatStorage(tmp_path / "chats")
    storage.save(session)
    loaded = storage.load(session.chat_id)

    result = next(m for m in loaded.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == "I promise."
    assert [(event.name, event.result) for event in result.tool_events] == [
        ("create_entry", "Created memory 'Promise'.")
    ]
    assert [(m.title, m.content) for m in loaded.persona_by_id("kevin").memories] == [
        ("Promise", "Kevin promised to repay it.")
    ]
    assert loaded.memories == []
    assert [m.role for m in loaded.messages] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]
    for message in loaded.messages:
        api_message = message.to_api_message()
        assert "tool_events" not in api_message
        assert "speaker" not in api_message
    # Metadata persists in the JSON while remaining invisible to the LLM.
    saved = json.loads((tmp_path / "chats" / "Scene.json").read_text(encoding="utf-8"))
    tool_payload = next(m for m in saved["messages"] if m["role"] == "tool")
    assert tool_payload["tool_events"][0]["name"] == "create_entry"


def test_prompt_guidance_for_persona_tools_and_narrator_non_duplication():
    for term in (
        "character_note",
        "memory",
        "create_entry",
        "list_entries",
        "edit_entry",
        "delete_entry",
        "sparingly",
        "Never mention tools",
        "one to four sentences",
        SILENCE_MARKER,
    ):
        assert term in PERSONA_INSTRUCTIONS
    assert (
        "Triggered personas record their own personal notes and memories, so "
        "do not duplicate what a persona just saved; use chat-level memories "
        "for shared world state."
    ) in NARRATOR_INSTRUCTIONS
    # Direction is the exception, not the default; the Narrator must not
    # puppeteer personas.
    assert "Triggering a persona without `direction` is the default" in (
        NARRATOR_INSTRUCTIONS
    )
    assert "Never write a persona's dialogue" in NARRATOR_INSTRUCTIONS
    assert "Never add direction to ordinary conversation" in (
        NARRATOR_INSTRUCTIONS
    )
    assert "react freely" in PERSONA_INSTRUCTIONS
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    assert PERSONA_INSTRUCTIONS in build_persona_prompt(session, kevin)
    assert NARRATOR_INSTRUCTIONS in build_narrator_prompt(session)


# -- stopping a persona tool loop -------------------------------------------------


async def test_stop_during_persona_tool_loop_keeps_partial_output():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    client.queue_stream(
        [
            tool_delta(
                "p1",
                "create_entry",
                {
                    "kind": "character_note",
                    "title": "Debt",
                    "content": "Kevin owes the firm money.",
                },
            )
        ]
    )
    # Stop fires after the first delta of the persona's visible reply.
    client.queue_stream([ContentDelta("I owe—"), ContentDelta(" them all.")])
    session = make_scene_session()
    kevin = session.persona_by_id("kevin")
    engine = SceneEngine(client, session)
    callback, collector = stop_after_first_content(engine)

    await engine.send("Go", callback)

    result = next(m for m in session.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == "I owe—"
    assert [event.name for event in result.tool_events] == ["create_entry"]
    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Debt", "Kevin owes the firm money.")
    ]
    assert session.interruption_facts == [INTERRUPTION_FACT]
    # The transcript stays protocol-valid: the Narrator's trigger tool call
    # is immediately followed by its single tool result.
    assert [m.role for m in session.messages] == ["user", "assistant", "tool"]
    assert session.messages[1].tool_calls[0].id == "call_1"
    assert session.messages[2].tool_call_id == "call_1"
    assert len(client.calls) == 3
    assert len(collector.of_type(TurnDone)) == 1


# -- butt-ins ---------------------------------------------------------------------


async def test_queued_butt_in_is_the_narrators_next_input():
    client = FakeClient()
    client.queue_stream([ContentDelta("Sure.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)

    engine.queue_message("Kevin, sit down.")
    await engine.send("Go", EventCollector())

    # The butt-in reached the Narrator's context as a user message before the
    # Narrator's first round was built (after the opening message).
    first_round_messages = client.calls[0]["messages"]
    users = [m for m in first_round_messages if m["role"] == "user"]
    assert users == [
        {"role": "user", "content": "Go"},
        {"role": "user", "content": "Kevin, sit down."},
    ]
    assert not engine.has_queued_messages
    # Blank butt-ins are ignored.
    engine.queue_message("   ")
    assert not engine.has_queued_messages


async def test_butt_in_during_wrap_up_gets_one_more_round():
    client = FakeClient()
    # Round 1: the Narrator starts wrapping up (no tool calls)...
    client.queue_stream([ContentDelta("And everyone looks at you.")])
    # ...but the user butt in, so the Narrator gets one more round.
    client.queue_stream([ContentDelta("Kevin waits for your answer.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()
    queued = {"done": False}

    async def callback(event) -> None:
        # The user butts in while the Narrator is wrapping up.
        await collector(event)
        if not queued["done"] and isinstance(event, ContentDelta):
            queued["done"] = True
            engine.queue_message("Actually, I have a question.")

    reply = await engine.send("Go", callback)

    assert reply == "Kevin waits for your answer."
    assert len(client.calls) == 2
    # The butt-in is in the transcript as a user message before round 2.
    user_messages = [m for m in session.messages if m.role == "user"]
    assert [m.content for m in user_messages] == ["Go", "Actually, I have a question."]
    # Exactly one TurnDone, after the extra round.
    assert len(collector.of_type(TurnDone)) == 1


# -- stop -------------------------------------------------------------------------


async def test_stop_keeps_partial_output_and_records_the_fact():
    client = FakeClient()
    client.queue_stream(
        [
            ContentDelta("The tension rises."),
            trigger_delta("call_1", "kevin"),  # never consumed: Stop interrupts
        ]
    )
    session = make_scene_session()
    engine = SceneEngine(client, session)
    callback, collector = stop_after_first_content(engine)

    reply = await engine.send("Go", callback)

    # Partial output is kept (no rollback), the fact is recorded, the turn ends.
    assert reply == "The tension rises."
    assert session.interruption_facts == [INTERRUPTION_FACT]
    assistant_messages = [m for m in session.messages if m.role == "assistant"]
    assert [m.content for m in assistant_messages] == ["The tension rises."]
    assert session.messages[0].role == "user"  # not rolled back
    assert collector.of_type(TurnDone)[0].reply == "The tension rises."
    # The queued tool call never ran; no trigger entry exists.
    assert collector.of_type(ToolActivity) == []
    assert engine.stop_requested


async def test_stop_during_persona_round_keeps_the_partial_speech():
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin")])
    # The second delta lets the engine notice the stop mid-persona-round.
    client.queue_stream([ContentDelta("I think—"), ContentDelta(" and—")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    callback, collector = stop_after_first_content(engine)

    await engine.send("Go", callback)

    result = next(m for m in session.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == "I think—"
    assert session.interruption_facts == [INTERRUPTION_FACT]


async def test_stop_fills_remaining_tool_results_to_keep_history_valid():
    client = FakeClient()
    client.queue_stream(
        [
            trigger_delta("call_1", "kevin", "greet"),
            tool_delta("call_2", "create_persona", {"name": "Maya"}, index=1),
        ]
    )
    client.queue_stream([ContentDelta("Hello—"), ContentDelta("—")])  # Stop mid-round
    session = make_scene_session()
    engine = SceneEngine(client, session)
    callback, collector = stop_after_first_content(engine)

    await engine.send("Go", callback)

    results = [m for m in session.messages if m.role == "tool"]
    # The trigger's partial utterance is kept, attributed to Kevin...
    assert results[0].speaker == "kevin"
    assert results[0].content == "Hello—"
    # ...and the later call in the same round gets an in-world skip note so
    # every tool call still has a result (protocol-valid history).
    assert results[-1].content == "Skipped: the user stopped the scene."
    assert results[-1].tool_call_id == "call_2"
    assert results[-1].speaker is None
    assert session.interruption_facts == [INTERRUPTION_FACT]


async def test_stop_drops_queued_butt_ins():
    client = FakeClient()
    session = make_scene_session()
    engine = SceneEngine(client, session)
    engine.queue_message("Wait!")
    engine.stop()
    assert not engine.has_queued_messages


async def test_stop_fact_persists_across_reload(tmp_path):
    client = FakeClient()
    # Two deltas: Stop fires after the first, so the engine notices it
    # mid-stream (between events) and records the interruption fact.
    client.queue_stream([ContentDelta("The fight escalates."), ContentDelta(" further.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    callback, _ = stop_after_first_content(engine)
    await engine.send("Go", callback)

    storage = ChatStorage(tmp_path / "chats")
    storage.save(session)
    loaded = storage.load(session.chat_id)

    assert loaded.interruption_facts == [INTERRUPTION_FACT]
    # The Narrator sees the interruption in-world on the next turn.
    assert INTERRUPTION_FACT in build_narrator_prompt(loaded)


# -- persistence and compatibility --------------------------------------------------


async def test_scene_round_trip_preserves_cast_and_attribution(tmp_path):
    client = FakeClient()
    client.queue_stream([trigger_delta("call_1", "kevin", "greet")])
    client.queue_stream([ContentDelta(SILENCE_MARKER)])
    client.queue_stream([ContentDelta("Kevin says nothing.")])
    session = make_scene_session()
    session.scene_prompt = "A tense dinner."
    kevin = session.persona_by_id("kevin")
    kevin.add_character_note("Hates being late.")
    kevin.add_memory(MemoryEntry("Forgot the rings."))
    await SceneEngine(client, session).send("Go", EventCollector())

    storage = ChatStorage(tmp_path / "chats")
    storage.save(session)
    loaded = storage.load(session.chat_id)

    assert loaded.is_scene()
    assert loaded.scene_prompt == "A tense dinner."
    assert len(loaded.personas) == 1
    restored = loaded.persona_by_id("kevin")
    assert restored.name == "Kevin"
    assert [n.content for n in restored.character_notes] == ["Hates being late."]
    assert [m.content for m in restored.memories] == ["Forgot the rings."]
    # Speaker attribution survives the round trip.
    result = next(m for m in loaded.messages if m.role == "tool")
    assert result.speaker == "kevin"
    assert result.content == SILENCE_MARKER


def test_legacy_chat_dict_loads_as_chat_mode():
    """v0.3.0 saves have no mode/personas keys; they load as 1:1 chats."""
    legacy = {
        "title": "Old chat",
        "system_prompt": "You are Kudos.",
        "messages": [{"role": "user", "content": "Hi"}],
    }
    session = ChatSession.from_dict(legacy)
    assert session.mode == MODE_CHAT
    assert not session.is_scene()
    assert session.personas == []
    assert session.scene_prompt == ""
    assert session.interruption_facts == []
    # And the factory still gives it the plain engine.
    assert isinstance(create_engine(FakeClient(), session), ChatEngine)


def test_create_engine_picks_the_scene_engine():
    scene = make_scene_session()
    assert isinstance(create_engine(FakeClient(), scene), SceneEngine)
    chat = ChatSession(title="Chat", system_prompt="Hi")
    assert isinstance(create_engine(FakeClient(), chat), ChatEngine)


# -- defensive cap ------------------------------------------------------------------


async def test_round_cap_ends_the_turn_with_a_toolless_complete():
    client = FakeClient()
    # Every round triggers a persona; the cap is hit before the Narrator ends.
    for round_index in range(MAX_SCENE_ROUNDS):
        client.queue_stream(
            [trigger_delta(f"call_{round_index}", "kevin", f"round {round_index}")]
        )
        client.queue_stream([ContentDelta(f"Answer {round_index}.")])
    client.queue_complete("The scene rests.")
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Go", collector)

    assert reply == "The scene rests."
    assert session.messages[-1].content == "The scene rests."
    assert len(collector.of_type(TurnDone)) == 1
    # MAX_SCENE_ROUNDS tool rounds + the final toolless complete.
    assert len(client.calls) == 2 * MAX_SCENE_ROUNDS + 1

async def test_scene_continue_turn_advances_without_user_message():
    client = FakeClient()
    client.queue_stream([ContentDelta("The room settles into silence.")])
    session = make_scene_session()
    session.messages = [
        Message("user", "Start the scene."),
        Message("assistant", "Kevin looks up."),
    ]
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.continue_turn(collector)

    assert reply == "The room settles into silence."
    assert [message.role for message in session.messages] == [
        "user",
        "assistant",
        "assistant",
    ]
    system = client.calls[0]["messages"][0]["content"]
    assert "gone quiet" in system
    assert "trigger_persona" in system


async def test_scene_opening_turn_sets_stage_without_user_message():
    """v2.2.0: the Narrator opens a brand-new Scene chat on its own."""
    client = FakeClient()
    client.queue_stream([ContentDelta("The rain drums on the rooftop above you.")])
    session = make_scene_session()
    engine = SceneEngine(client, session)
    collector = EventCollector()

    reply = await engine.opening_turn(collector)

    assert reply == "The rain drums on the rooftop above you."
    # The narration is the first (and only) message; nothing user-side.
    assert [message.role for message in session.messages] == ["assistant"]
    assert session.messages[0].content == "The rain drums on the rooftop above you."
    system = client.calls[0]["messages"][0]["content"]
    assert "scene has just begun" in system
    # The opening may still use the cast tools (create/trigger personas).
    assert "create_persona" in system
    assert "trigger_persona" in system
