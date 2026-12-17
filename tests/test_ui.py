"""UI tests driven through Textual's Pilot (headless)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from kudos.core.engine import ChatEngine
from kudos.core.session import ChatSession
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


async def test_setup_screen_preset_flow(app):
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        # The first bundled preset is preselected and its text loaded.
        prompt = app.screen.query_one("#prompt-area")
        assert prompt.text.strip()
        # Switching presets replaces the prompt text.
        from textual.widgets import Select

        select = app.screen.query_one("#preset-select", Select)
        select.value = "Potato Consultant"
        await pilot.pause()
        assert "potatoes" in prompt.text.lower()
        # Back returns to the menu.
        await pilot.click("#back-btn")
        assert isinstance(app.screen, MenuScreen)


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
                name="note_character",
                arguments='{"note": "Kudos likes tea."}',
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

        assert session.character_notes == ["Kudos likes tea."]
        system_texts = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container Markdown")
        ]
        assert any("note_character" in t for t in system_texts)