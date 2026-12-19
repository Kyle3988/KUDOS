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


async def test_setup_screen_preset_flow(app):
    from kudos.config import Settings

    # Out-of-the-box settings (independent of any real settings.json).
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        from textual.widgets import Select

        # v0.2.0: new chats default to the "Kudos default" preset (not the
        # alphabetical-first "Dungeon Master"), and its text is loaded.
        select = app.screen.query_one("#preset-select", Select)
        prompt = app.screen.query_one("#prompt-area")
        assert select.value == "Kudos default"
        assert "Your name is Kudos" in prompt.text
        # Switching presets replaces the prompt text.
        select.value = "Potato Consultant"
        await pilot.pause()
        assert "potatoes" in prompt.text.lower()
        # Back returns to the menu.
        await pilot.click("#back-btn")
        assert isinstance(app.screen, MenuScreen)


async def test_setup_honors_configured_default_prompt(app):
    """The settings default_prompt decides Setup's initial selection."""
    from kudos.config import Settings
    from textual.widgets import Select

    app.settings = Settings(default_prompt="Dungeon Master")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        select = app.screen.query_one("#preset-select", Select)
        assert select.value == "Dungeon Master"
        assert "dungeon" in app.screen.query_one("#prompt-area").text.lower()


async def test_setup_saved_prompt_appears_in_dropdown(app, tmp_path, monkeypatch):
    """Saved prompts from prompts/ are listed between bundled and Custom."""
    from kudos.core import prompts as prompts_module
    from kudos.core.prompts import save_prompt
    from textual.widgets import Select

    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path / "prompts")
    save_prompt("Tea Expert", "You are a master of tea. steep precisely.")

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        select = app.screen.query_one("#preset-select", Select)
        values = [value for _, value in select._options if value is not Select.NULL]
        # Bundled first, then saved, then Custom last.
        assert values.index("Kudos default") < values.index("Tea Expert")
        assert values[-1] == "Custom"
        # Selecting a saved prompt loads its text.
        select.value = "Tea Expert"
        await pilot.pause()
        assert "master of tea" in app.screen.query_one("#prompt-area").text


async def test_setup_save_as_preset_flow(app, tmp_path, monkeypatch):
    """"Save as preset…" writes Name.md and refreshes the dropdown."""
    from kudos.core import prompts as prompts_module
    from kudos.core.prompts import list_prompts
    from textual.widgets import Input, Select, TextArea

    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path / "prompts")

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        # Edit the prompt text, then save it under a new name.
        app.screen.query_one("#prompt-area", TextArea).load_text("You are a starship AI.")
        await pilot.click("#save-prompt-btn")
        await pilot.pause()
        assert await wait_until(
            lambda: type(app.screen).__name__ == "SavePromptDialog", pilot
        )
        app.screen.query_one("#prompt-name", Input).value = "Starship AI"
        await pilot.click("#save-prompt-save")
        assert await wait_until(lambda: isinstance(app.screen, SetupScreen), pilot)

        saved = list_prompts()
        assert [p.name for p in saved] == ["Starship AI"]
        assert (tmp_path / "prompts" / "Starship AI.md").read_text().strip() == (
            "You are a starship AI."
        )
        # The dropdown now offers the saved prompt and it is selected.
        select = app.screen.query_one("#preset-select", Select)
        values = [value for _, value in select._options if value is not Select.NULL]
        assert "Starship AI" in values
        assert select.value == "Starship AI"


async def test_setup_save_as_preset_cancel_writes_nothing(app, tmp_path, monkeypatch):
    from kudos.core import prompts as prompts_module
    from kudos.core.prompts import list_prompts
    from textual.widgets import Input

    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path / "prompts")

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        await pilot.click("#save-prompt-btn")
        assert await wait_until(
            lambda: type(app.screen).__name__ == "SavePromptDialog", pilot
        )
        app.screen.query_one("#prompt-name", Input).value = "Nope"
        await pilot.click("#save-prompt-cancel")
        assert await wait_until(lambda: isinstance(app.screen, SetupScreen), pilot)
        assert list_prompts() == []


async def test_start_chat_uses_selected_preset(app):
    """Starting a chat stamps the session with the chosen preset name."""
    from textual.widgets import Input, Select

    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        app.screen.query_one("#endpoint", Input).value = "http://localhost:11434/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        app.screen.query_one("#preset-select", Select).value = "Spaceship AI"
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


async def test_settings_prompt_dropdown_options_and_visibility(app, tmp_path, monkeypatch):
    """Settings offers bundled + saved prompts + Custom (free text)."""
    from kudos.config import CUSTOM_PROMPT, Settings
    from kudos.core import prompts as prompts_module
    from kudos.core.prompts import save_prompt
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Select, TextArea

    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path / "prompts")
    save_prompt("Tea Expert", "You are a master of tea.")
    app.settings = Settings(default_prompt=CUSTOM_PROMPT, default_prompt_text="Free text.")

    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        select = app.screen.query_one("#default-prompt-select", Select)
        options = {
            label: value for label, value in select._options if value is not Select.NULL
        }
        # Bundled presets and the saved prompt are options; Custom maps to the
        # sentinel value used by settings.json.
        assert "Kudos default" in options
        assert options["Tea Expert"] == "Tea Expert"
        assert options["Custom (free text)"] == CUSTOM_PROMPT
        # The saved custom text is shown while Custom is selected…
        assert select.value == CUSTOM_PROMPT
        prompt_area = app.screen.query_one("#settings-prompt", TextArea)
        assert prompt_area.display
        assert prompt_area.text.strip() == "Free text."
        # …and hidden once a named prompt is chosen.
        select.value = "Kudos default"
        await pilot.pause()
        assert not prompt_area.display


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


async def test_settings_save_persists_default_prompt(app, tmp_path, monkeypatch):
    """Saving the Settings screen persists default_prompt (not free text)."""
    import kudos.ui.app as app_module
    from kudos.config import CUSTOM_PROMPT, Settings
    from kudos.core import prompts as prompts_module
    from kudos.core.prompts import save_prompt
    from kudos.ui.screens.settings_screen import SettingsScreen
    from textual.widgets import Input, Select

    saved: list = []
    monkeypatch.setattr(app_module, "save_settings", lambda settings: saved.append(settings))
    monkeypatch.setattr(prompts_module, "PROMPTS_DIR", tmp_path / "prompts")
    save_prompt("Tea Expert", "You are a master of tea.")
    app.settings = Settings(default_prompt=CUSTOM_PROMPT, default_prompt_text="Free text.")

    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        app.screen.query_one("#default-prompt-select", Select).value = "Tea Expert"
        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.pause()
        await pilot.click("#save-btn")
        await pilot.pause()
        assert len(saved) == 1
        assert app.settings.default_prompt == "Tea Expert"
        assert app.settings.default_prompt_text == ""
        assert app.settings.endpoint == "http://localhost:9999/v1"
        assert saved[0] == app.settings