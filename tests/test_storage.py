from kudos.core.session import ChatSession, MemoryEntry, Message, ToolCall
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
    chat.memories.append(MemoryEntry("User likes tea.", [0]))
    chat.add_character_note("Kudos is cheeky.")
    path = storage.save(chat)
    assert path.exists()

    loaded = storage.load(chat.chat_id)
    assert loaded.title == "Tea chat"
    assert loaded.messages[0].content == "Hello"
    assert loaded.memories[0].content == "User likes tea."
    assert loaded.character_notes == ["Kudos is cheeky."]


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


def test_no_tmp_files_left_behind(tmp_path):
    storage = ChatStorage(tmp_path / "chats")
    storage.save(make_chat())
    assert not list((tmp_path / "chats").glob("*.tmp"))