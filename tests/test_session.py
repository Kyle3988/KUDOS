"""Rewind and fork domain tests: truncation, protocol safety, restore, pruning."""

from __future__ import annotations

import pytest

from kudos.core.engine import ChatEngine
from kudos.core.scene import SILENCE_MARKER
from kudos.core.session import (
    ChatSession,
    MemoryEntry,
    Message,
    ToolCall,
    ToolEvent,
    safe_rewind_cut,
    transcript_entries,
)
from kudos.core.storage import ChatStorage
from tests.conftest import FakeClient


def _tool_call(call_id: str, name: str = "trigger_persona") -> ToolCall:
    return ToolCall(id=call_id, name=name, arguments='{"persona_id": "kevin"}')


def test_transcript_entries_lists_visible_messages_and_skips_plumbing():
    messages = [
        Message("user", "  Hello\n  there  "),
        Message("assistant", "", tool_calls=[_tool_call("c1")]),
        Message("tool", "Kevin: Hi!", tool_call_id="c1", speaker="kevin"),
        Message("tool", "secret tool plumbing", tool_call_id="c2"),
        Message("assistant", "A long narration " * 10),
        Message("tool", SILENCE_MARKER, tool_call_id="c3", speaker="kevin"),
    ]

    entries = transcript_entries(messages, preview_limit=30)

    assert [(e.index, e.role, e.speaker) for e in entries] == [
        (0, "user", None),
        (2, "tool", "kevin"),
        (4, "assistant", None),
        (5, "tool", "kevin"),
    ]
    assert entries[0].preview == "Hello there"
    assert entries[1].preview == "Kevin: Hi!"
    assert entries[2].preview.endswith("...")
    assert len(entries[2].preview) <= 30


def test_safe_rewind_cut_never_splits_tool_call_groups():
    messages = [
        Message("user", "Go"),
        Message(
            "assistant",
            "",
            tool_calls=[_tool_call("c1"), _tool_call("c2")],
        ),
        Message("tool", "One", tool_call_id="c1", speaker="kevin"),
        Message("tool", "Two", tool_call_id="c2", speaker="maria"),
        Message("assistant", "Done."),
    ]

    # Cutting after the first of two results expands back before the call.
    assert safe_rewind_cut(messages, 2, include_target=True) == 1
    # Cutting after the whole group keeps the valid group.
    assert safe_rewind_cut(messages, 3, include_target=True) == 4
    # Keeping only the assistant tool-call message drops the dangling call.
    assert safe_rewind_cut(messages, 1, include_target=True) == 1
    # A normal assistant message is safe to keep.
    assert safe_rewind_cut(messages, 4, include_target=True) == 5


def test_safe_rewind_cut_drops_orphan_tool_results():
    messages = [
        Message("user", "Go"),
        Message("tool", "orphan", tool_call_id="missing"),
    ]
    assert safe_rewind_cut(messages, 1, include_target=True) == 1


def test_rewind_to_assistant_keeps_it_and_leaves_input_empty():
    session = ChatSession(
        title="Trip",
        system_prompt="You are helpful.",
        messages=[
            Message("user", "Can you help me plan a weekend hiking trip?"),
            Message(
                "assistant",
                "Sure - where are you thinking of going, and how far each day?",
            ),
            Message("user", "Maybe the coastal trail, around 12 km a day."),
            Message(
                "assistant",
                "That trail is closed this weekend; try the ridge loop instead.",
            ),
        ],
    )
    session.memories = [
        MemoryEntry("Early plan", source_indices=[0, 1]),
        MemoryEntry("Later plan", source_indices=[2, 3]),
        MemoryEntry("Manual fact", source_indices=[]),
    ]
    session.add_character_note("User likes hills.")

    result = session.truncate_at(1)

    assert result.removed_messages == 2
    assert result.removed_memories == 1
    assert result.cut_index == 2
    assert result.restored_user_text is None
    assert [m.content for m in session.messages] == [
        "Can you help me plan a weekend hiking trip?",
        "Sure - where are you thinking of going, and how far each day?",
    ]
    assert [m.title for m in session.memories] == ["Early plan", "Manual fact"]
    assert [n.title for n in session.character_notes] == ["Note 1"]


def test_rewind_to_user_message_restores_it_and_keeps_prior_history():
    session = ChatSession(
        title="Trip",
        system_prompt="You are helpful.",
        messages=[
            Message("user", "Can you help me plan a weekend hiking trip?"),
            Message(
                "assistant",
                "Sure - where are you thinking of going, and how far each day?",
            ),
            Message("user", "Maybe the coastal trail, around 12 km a day."),
            Message(
                "assistant",
                "That trail is closed this weekend; try the ridge loop instead.",
            ),
        ],
    )
    session.memories = [MemoryEntry("Summary", source_indices=[2, 3])]

    result = session.truncate_at(2)

    assert result.removed_messages == 2
    assert result.removed_memories == 1
    assert result.cut_index == 2
    assert result.restored_user_text == "Maybe the coastal trail, around 12 km a day."
    assert [m.role for m in session.messages] == ["user", "assistant"]
    assert session.memories == []


def test_rewind_to_first_user_message_leaves_empty_transcript():
    session = ChatSession(
        title="Chat",
        system_prompt="Hi",
        messages=[Message("user", "Hello"), Message("assistant", "Hi!")],
    )

    result = session.truncate_at(0)

    assert result.restored_user_text == "Hello"
    assert result.removed_messages == 2
    assert session.messages == []


def test_reject_invalid_or_hidden_rewind_targets():
    session = ChatSession(
        title="Chat",
        system_prompt="Hi",
        messages=[
            Message("user", "Go"),
            Message("tool", "plumbing", tool_call_id="c1"),
        ],
    )
    with pytest.raises(ValueError):
        session.truncate_at(-1)
    with pytest.raises(ValueError):
        session.truncate_at(99)
    with pytest.raises(ValueError):
        session.truncate_at(1)
    assert len(session.messages) == 2


def test_rewind_scene_trigger_group_keeps_attribution_tool_events_and_cast():
    session = ChatSession(
        title="Scene",
        system_prompt="",
        mode="scene",
        messages=[
            Message("user", "Go"),
            Message("assistant", "", tool_calls=[_tool_call("c1")]),
            Message(
                "tool",
                "I say hello.",
                tool_call_id="c1",
                speaker="kevin",
                tool_events=[
                    ToolEvent(
                        name="create_entry",
                        call_id="p1",
                        arguments='{"kind": "memory", "title": "Hi"}',
                        result="Created memory 'Hi'.",
                    )
                ],
            ),
            Message("assistant", "The room settles."),
        ],
    )
    kevin = session.add_persona("Kevin", "A nervous accountant.")
    kevin.add_memory(MemoryEntry("Own memory."))

    result = session.truncate_at(2)

    assert result.restored_user_text is None
    assert result.removed_messages == 1
    assert [m.role for m in session.messages] == ["user", "assistant", "tool"]
    trigger_result = session.messages[2]
    assert trigger_result.speaker == "kevin"
    assert trigger_result.tool_events[0].name == "create_entry"
    assert session.persona_by_id("kevin") is not None
    assert [m.content for m in session.persona_by_id("kevin").memories] == [
        "Own memory."
    ]


def test_rewind_cutting_inside_trigger_group_drops_the_whole_group():
    session = ChatSession(
        title="Scene",
        system_prompt="",
        mode="scene",
        messages=[
            Message("user", "Go"),
            Message("assistant", "", tool_calls=[_tool_call("c1")]),
            Message(
                "tool",
                "Hello.",
                tool_call_id="c1",
                speaker="kevin",
            ),
        ],
    )

    result = session.truncate_at(1)

    assert result.restored_user_text == "Go"
    assert result.removed_messages == 3
    assert session.messages == []


def test_fork_at_is_isolated_and_titles_are_deduplicated(tmp_path):
    session = ChatSession(
        title="Trip",
        system_prompt="You are helpful.",
        preset_name="Kudos default",
        messages=[
            Message("user", "First"),
            Message("assistant", "Reply"),
            Message("user", "Second"),
            Message("assistant", "Later"),
        ],
    )
    session.add_character_note("Likes maps.")
    session.memories.append(MemoryEntry("Fact", title="Fact"))
    original_messages = [m.content for m in session.messages]
    original_id = session.chat_id

    fork, result = session.fork_at(1, taken_titles=["Trip"])
    assert fork.chat_id != original_id
    assert fork.title == "Trip (fork)"
    assert result.restored_user_text is None
    assert [m.content for m in fork.messages] == ["First", "Reply"]
    assert fork.preset_name == "Kudos default"
    assert [n.content for n in fork.character_notes] == ["Likes maps."]
    assert [m.content for m in fork.memories] == ["Fact"]
    # The original is untouched.
    assert session.chat_id == original_id
    assert session.title == "Trip"
    assert [m.content for m in session.messages] == original_messages
    # Mutating the fork's state does not leak into the original.
    fork.character_notes[0].content = "Changed."
    assert session.character_notes[0].content == "Likes maps."

    second, second_result = session.fork_at(
        2, taken_titles=["Trip", "Trip (fork)"]
    )
    assert second.title == "Trip (fork 2)"
    assert second_result.restored_user_text == "Second"
    assert [m.content for m in second.messages] == ["First", "Reply"]

    storage = ChatStorage(tmp_path / "chats")
    storage.save(session)
    storage.save(fork)
    assert storage.load(fork.chat_id).title == "Trip (fork)"
    assert len(storage.list_chats()) == 2


def test_engine_context_uses_rewound_history_and_pruned_memories():
    session = ChatSession(
        title="Trip",
        system_prompt="You are helpful.",
        messages=[
            Message("user", "First"),
            Message("assistant", "Reply"),
            Message("user", "Second"),
            Message("assistant", "Later"),
        ],
    )
    session.memories = [
        MemoryEntry("Later summary", source_indices=[2, 3], title="Later"),
    ]
    session.truncate_at(1)
    engine = ChatEngine(FakeClient(), session, message_threshold=0)

    api_messages = engine._build_messages()

    assert [m["content"] for m in api_messages if m["role"] != "system"] == [
        "First",
        "Reply",
    ]
    system = api_messages[0]["content"]
    assert "Later summary" not in system
