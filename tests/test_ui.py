"""UI tests driven through Textual's Pilot (headless)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kudos.core.engine import ChatEngine
from kudos.core.session import ChatSession, Message, ToolCall
from kudos.llm.events import ContentDelta, ReasoningDelta, ToolCallDelta
from kudos.ui.app import KudosApp
from kudos.ui.screens.chat_screen import ChatScreen
from kudos.ui.screens.menu_screen import MenuScreen
from kudos.ui.screens.setup_screen import SetupScreen
from tests.conftest import FakeClient


class KudosTestApp(KudosApp):
    """KudosApp pointed at a temp chats directory."""

    def __init__(self, chats_directory: Path):
        super().__init__(chats_directory=chats_directory)


async def wait_until(predicate, pilot, attempts: int = 100):
    for _ in range(attempts):
        await pilot.pause()
        if predicate():
            return True
    return False


@pytest.fixture
def app(tmp_path):
    return KudosTestApp(tmp_path / "chats")


async def test_menu_renders(app):
    async with app.run_test() as pilot:
        assert isinstance(app.screen, MenuScreen)
        assert app.screen.query_one("#new-chat") is not None
        assert app.screen.query_one("#chat-table") is not None
        await pilot.press("tab")  # app should stay alive and responsive


async def test_delete_last_chat_no_crash(app):
    """Regression: deleting the last saved chat crashed with CellDoesNotExist.

    After refresh_table() empties the DataTable, _selected_chat_id() queried a
    cell at the cursor coordinate that no longer existed. The guard returns
    None for an empty table, so Continue/Delete disable cleanly instead.
    """
    from textual.widgets import Button, DataTable

    async with app.run_test() as pilot:
        chat = ChatSession(
            title="Last chat",
            system_prompt="You are Kudos.",
            messages=[Message("user", "Hi"), Message("assistant", "Hello!")],
        )
        app.storage.save(chat)
        app.screen.refresh_table()
        await pilot.pause()

        table = app.screen.query_one("#chat-table", DataTable)
        assert table.row_count == 1
        assert not app.screen.query_one("#delete-chat", Button).disabled

        await pilot.click("#delete-chat")
        await pilot.pause()

        # The chat file is gone and the app stays alive.
        assert app.storage.list_chats() == []
        assert app.storage.find_path(chat.chat_id) is None
        assert table.row_count == 0
        # Both saved-chat actions are disabled on an empty table.
        assert app.screen.query_one("#continue-chat", Button).disabled
        assert app.screen.query_one("#delete-chat", Button).disabled
        # Menu is still responsive.
        await pilot.press("tab")


async def test_delete_one_of_several_chats(app):
    """Deleting one of several chats keeps the rest listed and buttons sane."""
    from textual.widgets import Button, DataTable

    async with app.run_test() as pilot:
        first = ChatSession(
            title="Alpha", system_prompt="You are Kudos.", messages=[Message("user", "Hi")]
        )
        second = ChatSession(
            title="Beta", system_prompt="You are Kudos.", messages=[Message("user", "Hi")]
        )
        app.storage.save(first)
        app.storage.save(second)
        app.screen.refresh_table()
        await pilot.pause()

        table = app.screen.query_one("#chat-table", DataTable)
        assert table.row_count == 2
        table.move_cursor(row=1)
        await pilot.pause()
        deleted_id = app.screen._selected_chat_id()
        assert deleted_id is not None
        survivor_id = (
            second.chat_id if deleted_id == first.chat_id else first.chat_id
        )

        await pilot.click("#delete-chat")
        await pilot.pause()

        assert app.storage.find_path(deleted_id) is None
        assert app.storage.load(survivor_id).chat_id == survivor_id
        assert table.row_count == 1
        # The remaining row is selectable, so the buttons stay enabled.
        assert not app.screen.query_one("#continue-chat", Button).disabled
        assert not app.screen.query_one("#delete-chat", Button).disabled
        await pilot.press("tab")


async def test_setup_screen_template_flow(app):
    from kudos.config import Settings
    from textual.widgets import Select, Static, TextArea

    # Out-of-the-box settings (independent of any real settings.json).
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        # v1.6.0: New Chat only selects a template; the prompt is read-only.
        select = app.screen.query_one("#template-select", Select)
        preview = app.screen.query_one("#template-preview", Static)
        assert select.value == "Kudos default"
        assert "Your name is Kudos" in str(preview.render())
        assert not app.screen.query("#prompt-area")
        assert not app.screen.query("#preset-select")
        assert not app.screen.query("#prompt-section")
        assert not app.screen.query("#save-prompt-btn")
        # Switching templates replaces the preview without an editor.
        select.value = "Potato Consultant"
        await pilot.pause()
        assert "potatoes" in str(preview.render()).lower()
        assert "Mode: 1:1 chat" in str(preview.render())
        # Back returns to the menu.
        await pilot.click("#back-btn")
        assert isinstance(app.screen, MenuScreen)


async def test_setup_honors_configured_default_template(app):
    """The settings default_template decides Setup's initial selection."""
    from kudos.config import Settings
    from textual.widgets import Select, Static

    app.settings = Settings(default_template="Dungeon Master")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        select = app.screen.query_one("#template-select", Select)
        assert select.value == "Dungeon Master"
        assert "dungeon" in str(
            app.screen.query_one("#template-preview", Static).render()
        ).lower()


async def test_setup_missing_default_template_falls_back_to_kudos(app):
    from kudos.config import Settings
    from textual.widgets import Select

    app.settings = Settings(default_template="Deleted Template")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        assert app.screen.query_one("#template-select", Select).value == "Kudos default"


async def test_setup_user_templates_appear_after_bundled(app):
    """User templates are listed after bundled presets and preview their data."""
    from kudos.core.templates import ChatTemplate, save_template
    from textual.widgets import Select, Static

    save_template(
        ChatTemplate(
            name="Tea Expert",
            prompt="You are a master of tea. steep precisely.",
        )
    )

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        select = app.screen.query_one("#template-select", Select)
        values = [value for _, value in select._options if value is not Select.NULL]
        assert values == [
            "Dungeon Master",
            "Kudos default",
            "Midnight Diner",
            "Potato Consultant",
            "Spaceship AI",
            "Tea Expert",
        ]
        select.value = "Tea Expert"
        await pilot.pause()
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "master of tea" in preview
        assert "Mode: 1:1 chat" in preview


async def test_setup_has_no_inline_save_prompt_dialog(app):
    """The old Setup save-as-preset flow is gone; template editing lives in Settings."""
    from textual.widgets import Input

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        assert not app.screen.query("#save-prompt-btn")
        assert not app.screen.query("#prompt-area")
        assert not app.screen.query("#save-prompt-dialog")
        # Only configuration inputs, no prompt editor.
        assert not app.screen.query("TextArea")
        await pilot.pause()
        assert not type(app.screen).__name__ == "SavePromptDialog"


async def test_start_chat_uses_selected_template(app):
    """Starting a chat stamps the session with the chosen template name."""
    from textual.widgets import Input, Select

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        app.screen.query_one("#endpoint", Input).value = "http://localhost:11434/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        app.screen.query_one("#template-select", Select).value = "Spaceship AI"
        await pilot.pause()
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        assert app.screen.session.preset_name == "Spaceship AI"
        assert "wayward comet" in app.screen.session.system_prompt.lower()


async def test_start_chat_switches_screen(app):
    """Regression: Start chat must REPLACE SetupScreen with ChatScreen.

    push_screen + pop_screen in the same frame pops the ChatScreen that was
    just pushed (pop targets the stack top), leaving SetupScreen active and
    tearing down ChatScreen's Header mid-mount (NoMatches / crash).
    """
    from textual.widgets import Input

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        # Make the form valid regardless of the real settings.json.
        app.screen.query_one("#endpoint", Input).value = "http://localhost:11434/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        # SetupScreen must be gone and ChatScreen must sit directly above
        # MenuScreen, so ChatScreen's Back button lands on the menu.
        # (The bare 'Screen' at the bottom is Textual's default app screen.)
        stack_names = [type(s).__name__ for s in app.screen_stack]
        assert "SetupScreen" not in stack_names
        assert stack_names[-2:] == ["MenuScreen", "ChatScreen"]
        await pilot.click("#back-menu")
        assert await wait_until(lambda: isinstance(app.screen, MenuScreen), pilot)
        assert "ChatScreen" not in [type(s).__name__ for s in app.screen_stack]


async def test_chat_send_streams_reply(app):
    session = ChatSession(title="Tea chat", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream(
        [ReasoningDelta("thinking about tea"), ContentDelta("Hello"), ContentDelta(" there")]
    )
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)

        user_input = app.screen.query_one("#user-input")
        user_input.insert("Hi Kudos!")
        await pilot.press("ctrl+enter")  # exercises the app-level binding

        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done, "turn did not finish"

        # Session state.
        assert [m.role for m in session.messages] == ["user", "assistant"]
        assert session.messages[-1].content == "Hello there"
        # Transcript widgets rendered.
        contents = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container Markdown")
        ]
        assert any("Hello there" in c for c in contents) or any(
            "Hi Kudos!" in c for c in contents
        )
        # 1:1 chats keep a clean titled speaker box for the assistant.
        titles = [
            str(widget.render())
            for widget in app.screen.query(".assistant-box .speaker-title")
        ]
        assert titles == ["Assistant"]
        # Input was cleared.
        assert user_input.text == ""
        # Chat was auto-saved.
        assert (tmp_chats(app) / "Tea chat.json").exists()


def tmp_chats(app: KudosTestApp) -> Path:
    return app.storage.directory


async def test_chat_stop_interrupts(app):
    session = ChatSession(title="Stop me", system_prompt="You are Kudos.")
    client = FakeClient()

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_stream(messages, *, tools=None):
        client.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
        started.set()
        yield ContentDelta("partial ")
        await release.wait()  # never set before we interrupt

    client.stream = slow_stream  # type: ignore[method-assign]
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Long thought…")
        await pilot.click("#send-btn")
        await asyncio.wait_for(started.wait(), timeout=5)
        await pilot.pause()

        await pilot.press("ctrl+s")  # stop generation
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done

        # Engine truncated the session back to pre-turn state…
        assert session.messages == []
        # …and the UI reports it and restores the typed text.
        system_texts = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container Markdown")
        ]
        assert any("interrupted" in t.lower() for t in system_texts)
        assert app.screen.query_one("#user-input").text == "Long thought…"


async def test_save_button_writes_file(app):
    session = ChatSession(title="New chat", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream([ContentDelta("ok")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#chat-title").value = "Renamed chat"
        await pilot.click("#save-chat")
        await pilot.pause()
        assert (tmp_chats(app) / "Renamed chat.json").exists()


async def test_tool_activity_shown_in_transcript(app):
    session = ChatSession(title="Tools", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=(
                    '{"kind": "character_note", "title": "Tea", '
                    '"content": "Kudos likes tea."}'
                ),
            )
        ]
    )
    client.queue_stream([ContentDelta("Noted.")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Remember something.")
        await pilot.press("ctrl+enter")
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done

        assert [(n.title, n.content) for n in session.character_notes] == [
            ("Tea", "Kudos likes tea.")
        ]
        # v0.3.0: the tool call is a collapsed Collapsible, not a flat line.
        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 1
        entry = entries[0]
        assert entry.title == "Entry created"
        assert entry.collapsed
        # Expanding reveals the exact recorded note and the result.
        entry.collapsed = False
        await pilot.pause()
        from textual.widgets import Static

        text = str(app.screen.query_one(".tool-body", Static).render())
        assert "Tool: create_entry" in text
        assert "Kudos likes tea." in text
        assert "Created character note 'Tea'." in text
        # The old flat live rendering is gone.
        system_texts = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container Markdown")
        ]
        assert not any("create_entry" in t for t in system_texts)


async def test_memory_entry_tool_has_no_duplicate_notice(app):
    session = ChatSession(title="Memory", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=(
                    '{"kind": "memory", "title": "Diner", '
                    '"content": "A rain-soaked roadside diner."}'
                ),
            )
        ]
    )
    client.queue_stream([ContentDelta("Noted.")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Remember the diner.")
        await pilot.press("ctrl+enter")
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done

        assert [(m.title, m.content) for m in session.memories] == [
            ("Diner", "A rain-soaked roadside diner.")
        ]
        entries = list(app.screen.query("#chat-container Collapsible"))
        assert [entry.title for entry in entries] == ["Entry created"]
        # The tool entry already carries the memory; no "Memory saved:" notice.
        system_texts = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container .system-msg")
        ]
        assert system_texts == []


def test_format_tool_arguments_variants():
    """Argument pretty-printing: key/value lines, raw fallback, empty cases."""
    from kudos.ui.screens.chat_screen import _format_tool_arguments

    assert (
        _format_tool_arguments('{"note": "Kudos likes tea."}')
        == "  note: Kudos likes tea."
    )
    assert _format_tool_arguments("") == "(no arguments)"
    assert _format_tool_arguments("{}") == "(no arguments)"
    assert _format_tool_arguments("{bad") == "{bad"  # invalid JSON -> raw text
    assert _format_tool_arguments("[1, 2]") == "[1, 2]"  # non-object JSON
    assert _format_tool_arguments('{"n": 3}') == "  n: 3"  # non-string value


async def test_tool_entry_reload_parity(app):
    """A reloaded chat renders the same expandable entries as the live stream."""
    from textual.widgets import Static

    session = ChatSession(title="Reload parity", system_prompt="You are Kudos.")
    session.messages = [
        Message("user", "Note this."),
        Message(
            "assistant",
            "Sure!",
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="create_entry",
                    arguments=(
                        '{"kind": "character_note", "title": "Tea", '
                        '"content": "Kudos likes tea."}'
                    ),
                )
            ],
        ),
        Message("tool", "Created character note 'Tea'.", tool_call_id="c1"),
        Message("assistant", "Done!"),
    ]
    # Full disk round-trip: save, load, render.
    app.storage.save(session)
    loaded = app.storage.load(session.chat_id)
    engine = ChatEngine(FakeClient(), loaded)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(loaded, engine))
        await pilot.pause()

        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 1
        entry = entries[0]
        assert entry.title == "Entry created"
        assert entry.collapsed
        entry.collapsed = False
        await pilot.pause()
        text = str(app.screen.query_one(".tool-body", Static).render())
        assert "Kudos likes tea." in text
        assert "Created character note 'Tea'." in text
        # Assistant content still renders around the tool entry…
        contents = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container Markdown")
        ]
        assert any("Sure!" in c for c in contents)
        assert any("Done!" in c for c in contents)
        # …and the old flat reload line is gone.
        assert not any("Kudos used tool" in c for c in contents)


async def test_unknown_tool_renders_generic_entry(app):
    """Future/unknown tools get a generic expandable entry, errors included."""
    from textual.widgets import Static

    session = ChatSession(title="Unknown tool", system_prompt="You are Kudos.")
    session.messages = [
        Message("user", "Brew something."),
        Message(
            "assistant",
            "",
            tool_calls=[
                ToolCall(id="x1", name="quantum_brew", arguments='{"cup": "large"}')
            ],
        ),
        Message("tool", "Error: Unknown tool: quantum_brew", tool_call_id="x1"),
    ]
    engine = ChatEngine(FakeClient(), session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()

        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 1
        entry = entries[0]
        assert entry.title == "Used tool: quantum_brew"
        entry.collapsed = False
        await pilot.pause()
        text = str(app.screen.query_one(".tool-body", Static).render())
        assert "cup: large" in text
        assert "Error: Unknown tool: quantum_brew" in text


async def test_invalid_tool_arguments_error_is_expanded(app):
    """A malformed live tool call shows raw arguments and the error expanded."""
    from textual.widgets import Static

    session = ChatSession(title="Bad args", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream(
        [
            ToolCallDelta(
                index=0, call_id="c1", name="create_entry", arguments="{not json"
            )
        ]
    )
    client.queue_stream([ContentDelta("Let me redo that.")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Remember this.")
        await pilot.press("ctrl+enter")
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done

        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 1
        entries[0].collapsed = False
        await pilot.pause()
        text = str(app.screen.query_one(".tool-body", Static).render())
        assert "{not json" in text  # raw fallback for invalid JSON
        assert "Error: Invalid JSON arguments for tool call." in text


async def test_settings_default_template_dropdown(app):
    """Settings selects a default template without an inline prompt editor."""
    from kudos.config import Settings
    from kudos.core.templates import ChatTemplate, save_template
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Select

    save_template(ChatTemplate(name="Tea Expert", prompt="You are a master of tea."))
    app.settings = Settings(default_template="Tea Expert")

    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        select = app.screen.query_one("#default-template-select", Select)
        values = [value for _, value in select._options if value is not Select.NULL]
        assert values == [
            "Dungeon Master",
            "Kudos default",
            "Midnight Diner",
            "Potato Consultant",
            "Spaceship AI",
            "Tea Expert",
        ]
        assert select.value == "Tea Expert"
        # Prompt text is edited only in the template library, not here.
        assert not app.screen.query("#default-prompt-select")
        assert not app.screen.query("#settings-prompt")


async def test_settings_default_template_falls_back_when_missing(app):
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Select

    app.settings = Settings(default_template="Deleted Template")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        assert (
            app.screen.query_one("#default-template-select", Select).value
            == "Kudos default"
        )


async def test_theme_restores_saved_theme_on_startup(app, monkeypatch):
    """A persisted valid theme is applied instead of resetting to kudos."""
    import kudos.ui.app as app_module
    from kudos.config import Settings

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(theme="textual-light")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.theme == "textual-light"
        assert app.get_theme("kudos") is not None
        # Restoring on startup needs no rewrite.
        assert saved == []


async def test_invalid_saved_theme_falls_back_and_persists_kudos(app, monkeypatch):
    import kudos.ui.app as app_module
    from kudos.config import Settings

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(theme="not-a-real-theme", model="keep-model")
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.theme == "kudos"
        assert app.settings.theme == "kudos"
        assert app.settings.model == "keep-model"
        assert saved and saved[0].theme == "kudos" and saved[0].model == "keep-model"


async def test_runtime_theme_change_is_persisted(app, monkeypatch):
    import kudos.ui.app as app_module
    from kudos.config import Settings

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(theme="kudos", model="keep-model")
    async with app.run_test() as pilot:
        await pilot.pause()
        app.theme = "textual-light"
        assert await wait_until(lambda: bool(saved), pilot)
        assert app.settings.theme == "textual-light"
        assert app.settings.model == "keep-model"
        assert saved[-1].theme == "textual-light"


def _patch_model_client(monkeypatch, responses):
    """Patch SettingsScreen's client with a scripted /models fake."""
    import kudos.ui.screens.settings_screen as settings_module
    from kudos.llm.client import LLMError

    calls: list[dict] = []

    class FakeModelsClient:
        def __init__(self, endpoint, model, api_key="", **kwargs):
            calls.append({"endpoint": endpoint, "model": model, "api_key": api_key})

        async def list_models(self):
            response = responses.pop(0) if len(responses) > 1 else responses[0]
            if isinstance(response, Exception):
                raise response
            if isinstance(response, list) and response and isinstance(response[0], Exception):
                raise response[0]
            return list(response)

        async def aclose(self):
            pass

    monkeypatch.setattr(settings_module, "OpenAICompatibleClient", FakeModelsClient)
    return calls


async def test_settings_model_dropdown_populated_and_saved(app, monkeypatch):
    """On mount Settings lists endpoint models and saves the chosen one."""
    import kudos.ui.app as app_module
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import CUSTOM_MODEL, SettingsScreen
    from textual.widgets import Input, Select

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    calls = _patch_model_client(monkeypatch, [["m1", "m2", "m3"]])
    app.settings = Settings(endpoint="http://fake/v1", model="m2", api_key="k")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        select = app.screen.query_one("#model-select", Select)
        assert await wait_until(
            lambda: any(value == "m3" for _, value in select._options), pilot
        )
        values = [value for _, value in select._options if value is not Select.NULL]
        assert values == ["m1", "m2", "m3", CUSTOM_MODEL]
        assert select.value == "m2"
        assert not app.screen.query_one("#model", Input).display
        assert calls[0] == {"endpoint": "http://fake/v1", "model": "m2", "api_key": "k"}

        select.value = "m3"
        await pilot.pause()
        assert app.screen.query_one("#model", Input).value == "m3"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert len(saved) == 1 and saved[0].model == "m3"


async def test_settings_model_dropdown_keeps_unlisted_current_via_custom(
    app, monkeypatch
):
    import kudos.config as config_module
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import CUSTOM_MODEL, SettingsScreen
    from textual.widgets import Input, Select

    _patch_model_client(monkeypatch, [["listed-a", "listed-b"]])
    app.settings = Settings(endpoint="http://fake/v1", model="saved-model")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        select = app.screen.query_one("#model-select", Select)
        assert await wait_until(
            lambda: any(value == "listed-b" for _, value in select._options), pilot
        )
        assert select.value == CUSTOM_MODEL
        model_input = app.screen.query_one("#model", Input)
        assert model_input.display
        assert model_input.value == "saved-model"

        # Choosing Custom again allows typing a manual id and saving it.
        model_input.value = "manual-model"
        saved: list = []
        import kudos.ui.app as app_module

        monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
        await pilot.click("#save-btn")
        await pilot.pause()
        assert saved and saved[0].model == "manual-model"


async def test_settings_model_dropdown_failure_fallback(app, monkeypatch):
    from kudos.config import Settings
    from kudos.llm.client import LLMError
    from kudos.ui.screens.settings_screen import CUSTOM_MODEL, SettingsScreen
    from textual.widgets import Input, Select, Static

    _patch_model_client(monkeypatch, [[LLMError("boom")]])
    app.settings = Settings(endpoint="http://fake/v1", model="keep-me")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        status = app.screen.query_one("#model-status", Static)
        assert await wait_until(lambda: "Could not load models" in str(status.render()), pilot)
        assert app.screen.query_one("#model-select", Select).value == CUSTOM_MODEL
        assert app.screen.query_one("#model", Input).display
        assert app.screen.query_one("#model", Input).value == "keep-me"


async def test_settings_model_dropdown_empty_fallback(app, monkeypatch):
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import CUSTOM_MODEL, SettingsScreen
    from textual.widgets import Input, Select, Static

    _patch_model_client(monkeypatch, [[]])
    app.settings = Settings(endpoint="http://fake/v1", model="keep-me")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        status = app.screen.query_one("#model-status", Static)
        assert await wait_until(lambda: "no models" in str(status.render()).lower(), pilot)
        assert app.screen.query_one("#model-select", Select).value == CUSTOM_MODEL
        assert app.screen.query_one("#model", Input).display
        assert app.screen.query_one("#model", Input).value == "keep-me"


async def test_settings_model_refresh_uses_current_endpoint_and_key(app, monkeypatch):
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Input, Select

    responses = [["old-model"], ["new-model"]]
    calls: list[dict] = []
    import kudos.ui.screens.settings_screen as settings_module

    class FakeClient:
        def __init__(self, endpoint, model, api_key="", **kwargs):
            calls.append({"endpoint": endpoint, "api_key": api_key})

        async def list_models(self):
            return list(responses[min(len(calls) - 1, len(responses) - 1)])

        async def aclose(self):
            pass

    monkeypatch.setattr(settings_module, "OpenAICompatibleClient", FakeClient)
    app.settings = Settings(endpoint="http://one/v1", model="old-model", api_key="k1")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        select = app.screen.query_one("#model-select", Select)
        assert await wait_until(
            lambda: any(value == "old-model" for _, value in select._options), pilot
        )
        app.screen.query_one("#endpoint", Input).value = "http://two/v1"
        app.screen.query_one("#api-key", Input).value = "k2"
        await pilot.click("#refresh-models-btn")
        assert await wait_until(
            lambda: any(value == "new-model" for _, value in select._options), pilot
        )
        assert calls[-1] == {"endpoint": "http://two/v1", "api_key": "k2"}


async def test_settings_compaction_fields_save_and_validate(app, monkeypatch):
    import kudos.ui.app as app_module
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Input

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(theme="textual-light", message_threshold=35, compaction_window=6)
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        app.screen.query_one("#message-threshold", Input).value = "12"
        app.screen.query_one("#compaction-window", Input).value = "3"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert saved and saved[-1].message_threshold == 12
        assert saved[-1].compaction_window == 3
        assert saved[-1].theme == "textual-light"

        # Invalid values never crash; safe fallbacks are persisted.
        app.screen.query_one("#message-threshold", Input).value = "-5"
        app.screen.query_one("#compaction-window", Input).value = "zero"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert saved[-1].message_threshold == 12
        assert saved[-1].compaction_window == 3


async def test_settings_auto_continue_fields_save_and_validate(app, monkeypatch):
    import kudos.ui.app as app_module
    from kudos.config import Settings
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Input, Switch

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(theme="textual-light")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        assert app.screen.query_one("#auto-continue", Switch).value is False
        assert app.screen.query_one("#auto-continue-delay", Input).value == "30"
        app.screen.query_one("#auto-continue", Switch).value = True
        app.screen.query_one("#auto-continue-delay", Input).value = "12.5"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert saved[-1].auto_continue is True
        assert saved[-1].auto_continue_delay == 12.5

        # Invalid delay keeps the previous value.
        app.screen.query_one("#auto-continue-delay", Input).value = "zero"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert saved[-1].auto_continue_delay == 12.5


async def test_auto_continue_triggers_after_silence_when_enabled(app):
    from kudos.config import Settings

    app.settings = Settings(auto_continue=True, auto_continue_delay=0.1)
    session = ChatSession(title="Idle chat", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream([ContentDelta("First reply.")])
    client.queue_stream([ContentDelta("Continuing on my own.")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Hello")
        await pilot.press("ctrl+enter")
        for _ in range(100):
            await asyncio.sleep(0.01)
            await pilot.pause()
            if (
                not app.screen._generating
                and len(session.messages) >= 3
            ):
                break
        app.screen._cancel_auto_continue()
        assert not app.screen._generating
        assert len(client.calls) >= 2
        assert [m.role for m in session.messages][:3] == [
            "user",
            "assistant",
            "assistant",
        ]
        assert session.messages[-1].content == "Continuing on my own."
        assert "gone quiet" in client.calls[1]["messages"][0]["content"]


async def test_auto_continue_off_by_default_and_cancelled_by_typing(app):
    from kudos.config import Settings

    app.settings = Settings(auto_continue=False)
    session = ChatSession(title="Quiet chat", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream([ContentDelta("Only reply.")])
    client.queue_stream([ContentDelta("Second reply.")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Hello")
        await pilot.press("ctrl+enter")
        assert await wait_until(
            lambda: not app.screen._generating and len(client.calls) == 1, pilot
        )
        await asyncio.sleep(0.08)
        await pilot.pause()
        assert len(client.calls) == 1

        # With auto-continue enabled, typing in the input cancels the
        # pending continuation for the turn that just finished.
        app.settings = Settings(auto_continue=True, auto_continue_delay=0.2)
        app.screen.query_one("#user-input").insert("Next")
        await pilot.press("ctrl+enter")
        assert await wait_until(
            lambda: not app.screen._generating and len(client.calls) == 2, pilot
        )
        app.screen.query_one("#user-input").insert("Still writing")
        await asyncio.sleep(0.25)
        await pilot.pause()
        assert len(client.calls) == 2


async def test_start_chat_passes_compaction_settings_to_engine(app):
    from kudos.config import Settings
    from kudos.ui.screens.chat_screen import ChatScreen
    from textual.widgets import Input

    app.settings = Settings(message_threshold=9, compaction_window=2)
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert await wait_until(lambda: isinstance(app.screen, SetupScreen), pilot)
        app.screen.query_one("#endpoint", Input).value = "http://localhost:11434/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        assert app.screen.engine.message_threshold == 9
        assert app.screen.engine.compaction_window == 2


async def test_settings_save_persists_default_template(app, monkeypatch):
    """Saving Settings persists default_template and other fields together."""
    import kudos.ui.app as app_module
    from kudos.config import Settings
    from kudos.core.templates import ChatTemplate, save_template
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Input, Select

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda settings: saved.append(settings))
    save_template(ChatTemplate(name="Tea Expert", prompt="You are a master of tea."))
    app.settings = Settings(default_template="Kudos default")

    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        app.screen.query_one("#default-template-select", Select).value = "Tea Expert"
        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.pause()
        await pilot.click("#save-btn")
        await pilot.pause()
        assert len(saved) == 1
        assert app.settings.default_template == "Tea Expert"
        assert app.settings.endpoint == "http://localhost:9999/v1"
        assert saved[0] == app.settings


# -- extra-info toggle and activity indicator ---------------------------------


async def test_extra_info_toggle_history_preserves_state(app):
    """The header button hides/reveals saved tool entries without losing state."""
    from textual.widgets import Button

    session = ChatSession(title="Toggle history", system_prompt="You are Kudos.")
    session.messages = [
        Message("user", "Note this."),
        Message(
            "assistant",
            "Let me check.",
            tool_calls=[
                ToolCall(
                    id="c1",
                    name="create_entry",
                    arguments=(
                        '{"kind": "character_note", "title": "Tea", '
                        '"content": "Kudos likes tea."}'
                    ),
                )
            ],
        ),
        Message("tool", "Created character note 'Tea'.", tool_call_id="c1"),
        Message("assistant", "Done!"),
    ]
    engine = ChatEngine(FakeClient(), session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()

        button = app.screen.query_one("#toggle-extra-info", Button)
        entries = list(app.screen.query(".extra-info"))
        assert len(entries) == 1
        assert not entries[0].display
        assert str(button.label) == "Show extra"

        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert entries[0].display
        assert str(button.label) == "Hide extra"
        entries[0].collapsed = False
        await pilot.pause()

        await pilot.pause(0.25)
        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert not entries[0].display
        assert not entries[0].collapsed
        assert str(button.label) == "Show extra"
        # Main conversation widgets stay visible.
        assert all(box.display for box in app.screen.query(".speaker-box"))
        assert all(msg.display for msg in app.screen.query(".user-msg"))

        await pilot.pause(0.25)
        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert entries[0].display
        assert not entries[0].collapsed
        assert str(button.label) == "Hide extra"


async def test_extra_info_toggle_off_hides_future_stream_widgets(app):
    """Reasoning/tool widgets mounted while hidden stay hidden (default off)."""
    session = ChatSession(title="Toggle live", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream(
        [
            ReasoningDelta("pondering"),
            ContentDelta("Noting it."),
            ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=(
                    '{"kind": "character_note", "title": "Tea", '
                    '"content": "Kudos likes tea."}'
                ),
            ),
        ]
    )
    client.queue_stream([ReasoningDelta("thinking again"), ContentDelta("All done.")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        assert not app.screen._show_extra_info

        app.screen.query_one("#user-input").insert("Remember.")
        await pilot.press("ctrl+enter")
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done

        extras = list(app.screen.query(".extra-info"))
        assert len(extras) == 3  # two Thinking blocks + one tool entry
        assert all(not widget.display for widget in extras)
        # Main speaker boxes still show both the pre-tool and final replies.
        visible = [
            str(getattr(md, "_markdown", ""))
            for md in app.screen.query(".assistant-msg")
            if md.display
        ]
        assert any("Noting it." in text for text in visible)
        assert any("All done." in text for text in visible)

        await pilot.pause(0.25)
        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert all(widget.display for widget in extras)


async def test_extra_info_toggle_mid_stream_and_indicator_stays(app):
    """Toggle works while streaming; indicator is independent of extra info."""
    from textual.widgets import Collapsible, Static

    session = ChatSession(title="Mid-stream toggle", system_prompt="You are Kudos.")
    client = FakeClient()
    started = asyncio.Event()
    release = asyncio.Event()

    async def stream(messages, *, tools=None):
        client.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
        yield ReasoningDelta("secret thought")
        started.set()
        await release.wait()
        yield ContentDelta("Visible reply")

    client.stream = stream  # type: ignore[method-assign]
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Go.")
        await pilot.press("ctrl+enter")
        await asyncio.wait_for(started.wait(), timeout=5)
        await pilot.pause()

        reasoning = app.screen.query_one(".thinking-container", Collapsible)
        indicator = app.screen.query_one("#activity-indicator", Static)
        assert not reasoning.display  # hidden by default
        assert indicator.display
        assert str(indicator.render()) == "Assistant is thinking..."

        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert reasoning.display
        assert indicator.display  # Extra info visible, activity still shown.

        await pilot.pause(0.25)
        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert not reasoning.display
        assert indicator.display  # Extra info hidden, activity still shown.

        release.set()
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done
        assert not indicator.display
        visible = [
            str(getattr(md, "_markdown", ""))
            for md in app.screen.query(".assistant-msg")
            if md.display
        ]
        assert any("Visible reply" in text for text in visible)


async def test_activity_indicator_tracks_stages_in_1to1(app):
    """The indicator moves through thinking -> responding -> noting down."""
    from textual.widgets import Static

    session = ChatSession(title="Indicator", system_prompt="You are Kudos.")
    client = FakeClient()
    reached = {
        name: asyncio.Event() for name in ("thinking", "responding", "noting")
    }
    release = {
        name: asyncio.Event() for name in ("thinking", "responding", "noting")
    }
    call_no = 0

    async def stream(messages, *, tools=None):
        nonlocal call_no
        call_no += 1
        client.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
        if call_no == 1:
            yield ReasoningDelta("pondering")
            reached["thinking"].set()
            await release["thinking"].wait()
            yield ContentDelta("Noting this.")
            reached["responding"].set()
            await release["responding"].wait()
            yield ToolCallDelta(
                index=0,
                call_id="c1",
                name="create_entry",
                arguments=(
                    '{"kind": "character_note", "title": "Tea", '
                    '"content": "Kudos likes tea."}'
                ),
            )
        else:
            reached["noting"].set()
            await release["noting"].wait()
            yield ContentDelta("Done.")

    client.stream = stream  # type: ignore[method-assign]
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        indicator = app.screen.query_one("#activity-indicator", Static)
        assert not indicator.display

        app.screen.query_one("#user-input").insert("Go.")
        await pilot.press("ctrl+enter")

        assert await wait_until(lambda: reached["thinking"].is_set(), pilot)
        assert indicator.display
        assert str(indicator.render()) == "Assistant is thinking..."
        release["thinking"].set()

        assert await wait_until(lambda: reached["responding"].is_set(), pilot)
        assert str(indicator.render()) == "Assistant is responding..."
        release["responding"].set()

        assert await wait_until(lambda: reached["noting"].is_set(), pilot)
        assert str(indicator.render()) == "Assistant is noting down..."
        release["noting"].set()

        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done
        assert not indicator.display
        assert str(indicator.render()) == ""