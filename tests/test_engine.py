import asyncio

import pytest

from kudos.core.engine import ChatEngine
from kudos.core.session import ChatSession, MemoryEntry, Message
from kudos.llm.events import (
    ContentDelta,
    MemorySaved,
    ReasoningDelta,
    ToolActivity,
    TurnDone,
)
from tests.conftest import EventCollector, FakeClient


def make_session() -> ChatSession:
    return ChatSession(title="Test", system_prompt="You are Kudos.")


async def test_simple_turn():
    client = FakeClient()
    client.queue_stream(
        [ReasoningDelta("hmm"), ContentDelta("Hello"), ContentDelta(" world")]
    )
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Hi", collector)

    assert reply == "Hello world"
    assert [m.role for m in session.messages] == ["user", "assistant"]
    assert session.messages[-1].content == "Hello world"
    assert collector.of_type(ReasoningDelta)
    assert collector.of_type(TurnDone)[0].reply == "Hello world"
    # The system prompt was sent to the model.
    assert client.calls[0]["messages"][0]["role"] == "system"


async def test_system_prompt_includes_notes_and_memories():
    client = FakeClient()
    client.queue_stream([ContentDelta("ok")])
    session = make_session()
    session.add_character_note("Kudos is cheeky.")
    session.memories.append(MemoryEntry("User likes tea.", [0], title="Tea"))
    engine = ChatEngine(client, session)

    await engine.send("Hi", EventCollector())

    system = client.calls[0]["messages"][0]["content"]
    assert "- Note 1: Kudos is cheeky." in system
    assert "- Tea: User likes tea." in system


async def test_tool_loop_create_character_note():
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    arguments = (
        '{"kind": "character_note", "title": "Cheeky", '
        '"content": "Kudos is cheeky."}'
    )
    client.queue_stream(
        [
            ContentDelta("Sure!"),
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=arguments,
            ),
        ]
    )
    client.queue_stream([ContentDelta("Noted with a wink.")])
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Say something.", collector)

    assert reply == "Noted with a wink."
    assert [note.title for note in session.character_notes] == ["Cheeky"]
    assert [note.content for note in session.character_notes] == ["Kudos is cheeky."]
    roles = [m.role for m in session.messages]
    assert roles == ["user", "assistant", "tool", "assistant"]
    tool_message = session.messages[2]
    assert tool_message.tool_call_id == "c1"
    assert tool_message.content == "Created character note 'Cheeky'."
    # Second stream call must include the assistant tool_calls + tool result.
    second_call_messages = client.calls[1]["messages"]
    assert any(m.get("role") == "assistant" and m.get("tool_calls") for m in second_call_messages)
    assert any(m.get("role") == "tool" for m in second_call_messages)
    activities = collector.of_type(ToolActivity)
    assert activities and activities[0].name == "create_entry"
    # v0.3.0: the activity carries the full call payload for expandable UI.
    activity = activities[0]
    assert activity.call_id == "c1"
    assert activity.arguments == arguments
    assert activity.result == "Created character note 'Cheeky'."
    assert session.messages[2].content == activity.result


async def test_tool_loop_create_memory():
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=(
                    '{"kind": "memory", "title": "Mondays", '
                    '"content": "The user hates Mondays."}'
                ),
            ),
        ]
    )
    client.queue_stream([ContentDelta("Understood.")])
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    await engine.send("Remember this.", collector)

    assert len(session.memories) == 1
    assert session.memories[0].title == "Mondays"
    assert session.memories[0].content == "The user hates Mondays."
    assert session.memories[0].source_indices == []
    # Entry tools report through their ToolActivity block only; no duplicate
    # MemorySaved system notice.
    assert collector.of_type(MemorySaved) == []
    activities = collector.of_type(ToolActivity)
    assert [(a.name, a.result) for a in activities] == [
        ("create_entry", "Created memory 'Mondays'.")
    ]


async def test_structured_entry_list_edit_delete_round():
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    tool_calls = [
        (
            "c1",
            "create_entry",
            '{"kind": "character_note", "title": "Cheeky", '
            '"content": "Kudos is cheeky."}',
        ),
        (
            "c2",
            "create_entry",
            '{"kind": "memory", "title": "Tea", "content": "User likes tea."}',
        ),
        ("c3", "list_entries", '{"kind": "character_note"}'),
        (
            "c4",
            "edit_entry",
            '{"kind": "character_note", "title": " cheecky ", '
            '"content": "x"}',
        ),
        (
            "c5",
            "edit_entry",
            '{"kind": "character_note", "title": "CHEEKY", '
            '"content": "Kudos is cheeky and kind."}',
        ),
        ("c6", "list_entries", '{"kind": "memory"}'),
        ("c7", "delete_entry", '{"kind": "memory", "title": " tea "}'),
        ("c8", "list_entries", '{"kind": "memory"}'),
    ]
    stream_events = [
        ToolCallDelta(
            index=index,
            call_id=call_id,
            name=name,
            arguments=arguments,
        )
        for index, (call_id, name, arguments) in enumerate(tool_calls)
    ]
    client.queue_stream(stream_events)
    client.queue_stream([ContentDelta("All done.")])
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("Manage entries.", collector)

    assert reply == "All done."
    # c4 targeted a missing title and failed cleanly; c5 edited the real one
    # case-insensitively. Memory c2 was created then deleted by c7.
    assert [(n.title, n.content) for n in session.character_notes] == [
        ("Cheeky", "Kudos is cheeky and kind.")
    ]
    assert session.memories == []
    results = [m.content for m in session.messages if m.role == "tool"]
    assert results[0] == "Created character note 'Cheeky'."
    assert results[1] == "Created memory 'Tea'."
    assert "Character note entries:" in results[2]
    assert "Cheeky: Kudos is cheeky." in results[2]
    assert results[3] == (
        "Error: No character note titled 'cheecky'. "
        "Use list_entries to see available titles."
    )
    assert results[4] == "Updated character note 'Cheeky'."
    assert "Memory entries:" in results[5]
    assert "Tea: User likes tea." in results[5]
    assert results[6] == "Deleted memory 'Tea'."
    assert results[7] == "No memory entries."
    activities = collector.of_type(ToolActivity)
    assert len(activities) == len(tool_calls)
    assert [a.name for a in activities] == [name for _, name, _ in tool_calls]
    assert activities[3].result.startswith("Error:")


async def test_duplicate_title_is_rejected_without_overwrite():
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    session = make_session()
    session.memories.append(MemoryEntry("The user likes tea.", [], title="Tea"))
    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=(
                    '{"kind": "memory", "title": " tea ", '
                    '"content": "Replacement content."}'
                ),
            )
        ]
    )
    client.queue_stream([ContentDelta("Already remembered.")])
    engine = ChatEngine(client, session)
    collector = EventCollector()

    await engine.send("Hi", collector)

    assert len(session.memories) == 1
    assert session.memories[0].content == "The user likes tea."
    result = collector.of_type(ToolActivity)[0].result
    assert result.startswith("Error: A memory titled 'tea' already exists.")
    assert "edit_entry" in result


async def test_edit_and_delete_missing_title_return_errors():
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="edit_entry",
                arguments=(
                    '{"kind": "character_note", "title": "Missing", '
                    '"content": "Nope."}'
                ),
            ),
            ToolCallDelta(
                index=1,
                call_id="c2",
                name="delete_entry",
                arguments='{"kind": "memory", "title": "Missing"}',
            ),
        ]
    )
    client.queue_stream([ContentDelta("Done.")])
    session = make_session()
    engine = ChatEngine(client, session)

    await engine.send("Hi", EventCollector())

    results = [m.content for m in session.messages if m.role == "tool"]
    assert results[0].startswith("Error: No character note titled 'Missing'.")
    assert results[1].startswith("Error: No memory titled 'Missing'.")
    assert session.character_notes == [] and session.memories == []


async def test_invalid_tool_arguments_are_reported_to_model():
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    client.queue_stream(
        [ToolCallDelta(index=0, call_id="c1", name="create_entry", arguments="{bad")]
    )
    client.queue_stream([ContentDelta("Let me retry properly.")])
    session = make_session()
    engine = ChatEngine(client, session)

    reply = await engine.send("Hi", EventCollector())

    assert reply == "Let me retry properly."
    assert session.character_notes == []
    assert session.messages[2].role == "tool"
    assert session.messages[2].content.startswith("Error:")


async def test_tool_activity_carries_error_result():
    """A failed call reports the error text on both the event and the message."""
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    client.queue_stream(
        [ToolCallDelta(index=0, call_id="c9", name="create_entry", arguments="{bad")]
    )
    client.queue_stream([ContentDelta("Let me retry properly.")])
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    await engine.send("Hi", collector)

    activity = collector.of_type(ToolActivity)[0]
    assert activity.call_id == "c9"
    assert activity.arguments == "{bad"
    assert activity.result == "Error: Invalid JSON arguments for tool call."
    # The persisted tool message carries the same result text.
    assert session.messages[2].content == activity.result


async def test_unknown_tool_activity_is_reported():
    """Unknown tool names still produce a ToolActivity with the error result."""
    client = FakeClient()
    from kudos.llm.events import ToolCallDelta

    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="u1",
                name="make_pasta",
                arguments='{"dish": "carbonara"}',
            )
        ]
    )
    client.queue_stream([ContentDelta("Oops, no such tool.")])
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    await engine.send("Hi", collector)

    activity = collector.of_type(ToolActivity)[0]
    assert activity.name == "make_pasta"
    assert activity.arguments == '{"dish": "carbonara"}'
    assert activity.result == "Error: Unknown tool: make_pasta"
    assert session.messages[2].tool_call_id == "u1"


async def test_auto_summarization_on_long_history():
    client = FakeClient()
    session = make_session()
    # 40 stored messages + the new user turn exceed the default 35 threshold.
    for i in range(20):
        session.messages.append(Message("user", f"message {i}"))
        session.messages.append(Message("assistant", f"reply {i}"))
    # Summarizer call first (runs before the streaming turn), then the reply.
    client.queue_complete("The user chatted about many things at length.")
    client.queue_stream([ContentDelta("Continuing naturally.")])
    engine = ChatEngine(client, session)
    collector = EventCollector()

    reply = await engine.send("And again?", collector)

    assert reply == "Continuing naturally."
    assert len(session.memories) == 1
    memory = session.memories[0]
    assert memory.title == "Conversation summary"
    assert memory.content == "The user chatted about many things at length."
    assert memory.source_indices == list(range(6))  # default window: oldest 6
    assert collector.of_type(MemorySaved)
    # The summarizer received only the oldest chunk, not the whole history.
    summary_call = client.calls[0]
    assert summary_call["kind"] == "complete"
    transcript = summary_call["messages"][0]["content"]
    assert "message 0" in transcript
    assert "message 1" in transcript
    assert "message 6" not in transcript  # later messages are not in this pass
    # Context drops the compacted messages and keeps the remaining <= 35.
    context = client.calls[1]["messages"]
    assert len(context) - 1 <= 35
    serialized = "\n".join(str(message.get("content", "")) for message in context[1:])
    assert "message 0" not in serialized
    assert "message 19" in serialized
    assert "And again?" in serialized
    # The full transcript stays stored on disk/in the session.
    assert len(session.messages) == 42  # 40 + new user + assistant reply


async def test_summarization_failure_does_not_break_turn():
    client = FakeClient()
    session = make_session()
    for i in range(20):
        session.messages.append(Message("user", f"msg {i}"))
        session.messages.append(Message("assistant", f"rep {i}"))
    client.queue_complete(RuntimeError("endpoint down"))
    client.queue_stream([ContentDelta("Still replying.")])
    engine = ChatEngine(client, session)

    reply = await engine.send("Again?", EventCollector())

    assert reply == "Still replying."
    assert session.memories == []
    # Even with summarization unavailable, the request context stays bounded.
    context = client.calls[1]["messages"]
    assert len(context) - 1 <= 35


async def test_threshold_zero_disables_summarization_and_trimming():
    client = FakeClient()
    session = make_session()
    for i in range(50):
        session.messages.append(Message("user", f"message {i}"))
        session.messages.append(Message("assistant", f"reply {i}"))
    client.queue_stream([ContentDelta("Full history received.")])
    engine = ChatEngine(client, session, message_threshold=0, compaction_window=3)

    reply = await engine.send("One more.", EventCollector())

    assert reply == "Full history received."
    assert session.memories == []
    assert [call["kind"] for call in client.calls] == ["stream"]
    context = client.calls[0]["messages"]
    # system + all 100 stored messages + the new user message, fully untrimmed.
    assert len(context) == 1 + 100 + 1
    assert context[1]["content"] == "message 0"
    assert context[2]["content"] == "reply 0"


async def test_custom_threshold_and_window_compact_oldest_chunk():
    client = FakeClient()
    session = make_session()
    for i in range(4):
        session.messages.append(Message("user", f"old {i}"))
    client.queue_complete("Summary of the first two.")
    client.queue_stream([ContentDelta("Answer.")])
    engine = ChatEngine(client, session, message_threshold=4, compaction_window=2)

    await engine.send("current question", EventCollector())

    # 5 active messages > 4 -> oldest 2 compacted, current user kept verbatim.
    assert [m.source_indices for m in session.memories] == [[0, 1]]
    assert session.memories[0].title == "Conversation summary"
    context = client.calls[1]["messages"]
    assert len(context) == 1 + 3
    assert [m["content"] for m in context[1:]] == [
        "old 2",
        "old 3",
        "current question",
    ]
    assert len(session.messages) == 6  # nothing deleted from transcript


async def test_cancel_truncates_session():
    client = FakeClient()

    async def exploding_stream(messages, *, tools=None):
        yield ContentDelta("partial")
        raise asyncio.CancelledError()

    async def stream(*args, **kwargs):
        async for event in exploding_stream(*args, **kwargs):
            yield event

    client.stream = stream  # type: ignore[method-assign]
    session = make_session()
    engine = ChatEngine(client, session)

    with pytest.raises(asyncio.CancelledError):
        await engine.send("Hi", EventCollector())

    assert session.messages == []  # user message rolled back


@pytest.mark.anyio
async def test_short_history_sent_in_full():
    client = FakeClient()
    client.queue_stream([ContentDelta("ok")])
    session = make_session()
    engine = ChatEngine(client, session)

    await engine.send("Hi", EventCollector())

    # system + user only
    assert len(client.calls[0]["messages"]) == 2




async def test_continue_turn_has_no_user_message_and_guides_model():
    client = FakeClient()
    client.queue_stream([ContentDelta("Still here.")])
    session = make_session()
    session.messages = [Message("user", "Hi"), Message("assistant", "Hello.")]
    engine = ChatEngine(client, session)
    collector = EventCollector()

    reply = await engine.continue_turn(collector)

    assert reply == "Still here."
    assert [m.role for m in session.messages] == ["user", "assistant", "assistant"]
    assert session.messages[-1].content == "Still here."
    assert collector.of_type(TurnDone)[0].reply == "Still here."
    system = client.calls[0]["messages"][0]["content"]
    assert "gone quiet" in system
    # The continuation guidance is not persisted into the session prompt.
    assert "gone quiet" not in session.system_prompt


async def test_continue_turn_cancellation_rolls_back_partial_output():
    class BlockingClient(FakeClient):
        async def stream(self, messages, *, tools=None):
            self.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
            from kudos.llm.events import ToolCallDelta

            yield ContentDelta("partial")
            yield ToolCallDelta(
                index=0,
                call_id="c1",
                name="list_entries",
                arguments='{"kind": "memory"}',
            )
            await asyncio.sleep(0)
            yield ContentDelta("never")

    client = BlockingClient()
    session = make_session()
    session.messages = [Message("user", "Hi"), Message("assistant", "Hello.")]
    engine = ChatEngine(client, session)

    async def on_event(event):
        if isinstance(event, ContentDelta):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await engine.continue_turn(on_event)
    assert [m.role for m in session.messages] == ["user", "assistant"]


async def test_opening_turn_has_no_user_message_and_guides_model():
    """v2.2.0: the AI-speaks-first opening runs without a user message."""
    client = FakeClient()
    client.queue_stream([ContentDelta("Welcome back! What shall we do today?")])
    session = make_session()
    engine = ChatEngine(client, session)
    collector = EventCollector()

    reply = await engine.opening_turn(collector)

    assert reply == "Welcome back! What shall we do today?"
    # The opening is the first (and only) message; nothing user-side.
    assert [m.role for m in session.messages] == ["assistant"]
    assert session.messages[-1].content == "Welcome back! What shall we do today?"
    assert collector.of_type(TurnDone)[0].reply == "Welcome back! What shall we do today?"
    system = client.calls[0]["messages"][0]["content"]
    assert "has just begun" in system
    assert "Open it yourself" in system
    # The opening guidance is ephemeral, not persisted into the session prompt.
    assert "has just begun" not in session.system_prompt


async def test_opening_turn_cancellation_rolls_back_to_empty_session():
    class BlockingClient(FakeClient):
        async def stream(self, messages, *, tools=None):
            self.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
            yield ContentDelta("partial")
            await asyncio.sleep(0)
            yield ContentDelta("never")

    client = BlockingClient()
    session = make_session()
    engine = ChatEngine(client, session)

    async def on_event(event):
        if isinstance(event, ContentDelta):
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await engine.opening_turn(on_event)
    # A brand-new chat rolls all the way back to empty.
    assert session.messages == []
