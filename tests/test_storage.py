import json

from kudos.core.session import (
    ChatSession,
    MemoryEntry,
    Message,
    ToolCall,
    ToolEvent,
)
from kudos.core.storage import ChatStorage


def make_chat(title="Tea chat", **kwargs) -> ChatSession:
    return ChatSession(
        title=title,
        system_prompt="You are Kudos.",
        messages=[Message("user", "Hello"), Message("assistant", "Hi!")],
        **kwargs,
    )


def test_save_and_load_roundtrip(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat()
    chat.memories.append(MemoryEntry("User likes tea.", [0], title="Tea"))
    chat.add_character_note("Kudos is cheeky.")
    path = storage.save(chat)
    assert path.exists()

    loaded = storage.load(chat.chat_id)
    assert loaded.title == "Tea chat"
    assert loaded.messages[0].content == "Hello"
    assert loaded.memories[0].content == "User likes tea."
    assert loaded.memories[0].title == "Tea"
    assert loaded.memories[0].source_indices == [0]
    assert [(n.title, n.content) for n in loaded.character_notes] == [
        ("Note 1", "Kudos is cheeky.")
    ]


def test_structured_entries_roundtrip_chat_and_persona(tmp_path):
    from kudos.core.session import CharacterNote, Persona

    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat()
    chat.create_entry("character_note", "Cheeky", "Kudos is cheeky.")
    chat.create_entry("memory", "Tea", "User likes tea.")
    chat.edit_entry("memory", "tea", "User loves tea.")
    persona = Persona(id="kevin", name="Kevin", description="An accountant.")
    persona.create_entry("character_note", "Debt", "Owes the firm money.")
    persona.create_entry("memory", "Invoice", "Signed the missing invoice.")
    chat.personas.append(persona)
    storage.save(chat)

    loaded = storage.load(chat.chat_id)
    assert [(n.title, n.content) for n in loaded.character_notes] == [
        ("Cheeky", "Kudos is cheeky.")
    ]
    assert [(m.title, m.content) for m in loaded.memories] == [
        ("Tea", "User loves tea.")
    ]
    restored = loaded.persona_by_id("kevin")
    assert [(n.title, n.content) for n in restored.character_notes] == [
        ("Debt", "Owes the firm money.")
    ]
    assert [(m.title, m.content) for m in restored.memories] == [
        ("Invoice", "Signed the missing invoice.")
    ]


def test_legacy_string_notes_and_untitled_memories_migrate(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    legacy = {
        "title": "Legacy chat",
        "system_prompt": "You are Kudos.",
        "chat_id": "legacy1",
        "messages": [{"role": "user", "content": "Hi"}],
        "character_notes": ["Kudos is cheeky.", "Kudos likes tea."],
        "memories": [
            {"content": "User has a cat.", "source_indices": [0]},
            {"content": "User lives in Lisbon."},
        ],
        "personas": [
            {
                "id": "kevin",
                "name": "Kevin",
                "character_notes": ["Nervous.", "Hates late trains."],
                "memories": [{"content": "Lost the report."}],
            }
        ],
    }
    path = tmp_path / "chats" / "Legacy chat.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(legacy), encoding="utf-8")

    loaded = storage.load("legacy1")
    assert [(n.title, n.content) for n in loaded.character_notes] == [
        ("Note 1", "Kudos is cheeky."),
        ("Note 2", "Kudos likes tea."),
    ]
    assert [(m.title, m.content) for m in loaded.memories] == [
        ("Memory 1", "User has a cat."),
        ("Memory 2", "User lives in Lisbon."),
    ]
    assert loaded.memories[0].source_indices == [0]
    kevin = loaded.persona_by_id("kevin")
    assert [(n.title, n.content) for n in kevin.character_notes] == [
        ("Note 1", "Nervous."),
        ("Note 2", "Hates late trains."),
    ]
    assert [(m.title, m.content) for m in kevin.memories] == [
        ("Memory 1", "Lost the report.")
    ]
    # Writes use the new structured shape.
    storage.save(loaded)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["character_notes"][0] == {
        "title": "Note 1",
        "content": "Kudos is cheeky.",
    }
    assert saved["memories"][0]["title"] == "Memory 1"
    assert saved["personas"][0]["character_notes"][0] == {
        "title": "Note 1",
        "content": "Nervous.",
    }
    assert saved["personas"][0]["memories"][0]["title"] == "Memory 1"


def test_list_chats_sorted_by_updated(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    old = make_chat("Old")
    new = make_chat("New")
    old.updated_at = "2020-01-01T00:00:00+00:00"
    storage.save(old)
    storage.save(new)
    chats = storage.list_chats()
    assert [chat.title for chat in chats] == ["New", "Old"]


def test_renaming_chat_does_not_duplicate_file(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat("First title")
    storage.save(chat)
    chat.title = "Second title"
    storage.save(chat)
    files = list((tmp_path / "chats").glob("*.json"))
    assert len(files) == 1
    assert files[0].stem == "Second title"
    assert storage.load(chat.chat_id).title == "Second title"


def test_title_sanitization(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat('Bad/Title:With*Chars?')
    path = storage.save(chat)
    assert path.stem == "BadTitleWithChars"
    chat.title = "   "
    path = storage.save(chat)
    assert path.stem == "Untitled chat"


def test_corrupt_files_are_skipped(tmp_path):
    directory = tmp_path / "chats"
    directory.mkdir()
    (directory / "broken.json").write_text("{oops", encoding="utf-8")
    (directory / "list.json").write_text("[1,2]", encoding="utf-8")
    storage = ChatStorage(directory)
    chat = make_chat("Good")
    storage.save(chat)
    chats = storage.list_chats()
    assert [c.title for c in chats] == ["Good"]


def test_load_missing_raises(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    try:
        storage.load("nope")
        raise AssertionError("expected FileNotFoundError")
    except FileNotFoundError:
        pass


def test_delete(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat()
    storage.save(chat)
    assert storage.delete(chat.chat_id) is True
    assert storage.list_chats() == []
    assert storage.delete(chat.chat_id) is False


def test_tool_call_message_persists(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat()
    chat.messages.append(
        Message(
            "assistant",
            "",
            tool_calls=[ToolCall("c1", "note_character", '{"note": "x"}')],
        )
    )
    chat.messages.append(Message("tool", "Character note recorded.", tool_call_id="c1"))
    storage.save(chat)
    loaded = storage.load(chat.chat_id)
    call = loaded.messages[2].tool_calls[0]
    assert (call.id, call.name, call.arguments) == ("c1", "note_character", '{"note": "x"}')
    assert loaded.messages[3].tool_call_id == "c1"


def test_tool_event_metadata_roundtrip_and_api_exclusion(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    chat = make_chat()
    trigger_result = Message(
        "tool",
        "I owe the firm money.",
        tool_call_id="c1",
        speaker="kevin",
        tool_events=[
            ToolEvent(
                name="create_entry",
                call_id="p1",
                arguments=(
                    '{"kind": "character_note", "title": "Debt", '
                    '"content": "Kevin owes the firm money."}'
                ),
                result="Created character note 'Debt'.",
            )
        ],
    )
    chat.messages.append(trigger_result)
    storage.save(chat)

    loaded = storage.load(chat.chat_id)
    message = loaded.messages[-1]
    assert message.speaker == "kevin"
    assert [(e.name, e.call_id, e.result) for e in message.tool_events] == [
        ("create_entry", "p1", "Created character note 'Debt'.")
    ]
    assert "Kevin owes the firm money." in message.tool_events[0].arguments
    # API request messages stay protocol-only: no speaker/tool-event metadata.
    assert message.to_api_message() == {
        "role": "tool",
        "content": "I owe the firm money.",
        "tool_call_id": "c1",
    }
    # Empty tool_events are not serialized at all.
    assert "tool_events" not in Message("tool", "ok", tool_call_id="c2").to_dict()


def test_message_tool_events_legacy_and_malformed_shapes():
    legacy = Message.from_dict(
        {"role": "tool", "content": "ok", "tool_call_id": "c1", "speaker": "kevin"}
    )
    assert legacy.tool_events == []
    bad_container = Message.from_dict(
        {"role": "tool", "content": "ok", "tool_events": "not a list"}
    )
    assert bad_container.tool_events == []
    mixed = Message.from_dict(
        {
            "role": "tool",
            "content": "ok",
            "tool_events": [
                None,
                "ignore me",
                {"name": "list_entries", "result": "No memory entries."},
            ],
        }
    )
    assert [(e.name, e.result) for e in mixed.tool_events] == [
        ("list_entries", "No memory entries.")
    ]
    assert mixed.tool_events[0].arguments == ""


def test_no_tmp_files_left_behind(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    storage.save(make_chat())
    assert not list((tmp_path / "chats").glob("*.tmp"))