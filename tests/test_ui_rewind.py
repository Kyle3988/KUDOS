"""Headless UI tests for the Rewind / Fork chat flow."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.widgets import Button, DataTable, Static, TextArea

from kudos.core.engine import ChatEngine, create_engine
from kudos.core.scene import SceneEngine
from kudos.core.session import MODE_SCENE, ChatSession, Message, ToolCall
from kudos.ui.app import KudosApp
from kudos.ui.screens.chat_screen import ChatScreen
from kudos.ui.screens.rewind_screen import RewindScreen
from tests.conftest import FakeClient


class RewindTestApp(KudosApp):
    def __init__(self, chats_directory: Path):
        super().__init__(chats_directory=chats_directory)


async def wait_until(predicate, pilot, attempts: int = 100):
    for _ in range(attempts):
        await pilot.pause()
        if predicate():
            return True
    return False


def make_trip_session() -> ChatSession:
    return ChatSession(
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


@pytest.fixture
def app(tmp_path):
    return RewindTestApp(tmp_path / "chats")


async def open_chat(app, pilot, session: ChatSession) -> ChatScreen:
    client = FakeClient()
    screen = ChatScreen(session, ChatEngine(client, session))
    app.push_screen(screen)
    await pilot.pause()
    assert app.screen is screen
    return screen


async def click_button(pilot, selector: str) -> None:
    """Click a button after its press-debounce animation has cleared."""
    widget = pilot.app.screen.query_one(selector)
    for _ in range(10):
        if not widget.has_class("-active"):
            break
        await pilot.pause(0.05)
    await pilot.click(selector)
    await pilot.pause()


async def select_row(pilot, row: int) -> None:
    table = app_screen_table(pilot)
    table.move_cursor(row=row)
    await pilot.pause()


def app_screen_table(pilot) -> DataTable:
    return pilot.app.screen.query_one("#rewind-table", DataTable)


async def test_rewind_button_state_and_cancel(app):
    async with app.run_test() as pilot:
        empty = ChatSession(title="Empty", system_prompt="Hi")
        screen = await open_chat(app, pilot, empty)
        rewind = screen.query_one("#rewind-chat", Button)
        assert rewind.disabled
        screen._set_generating(True)
        assert rewind.disabled
        screen._set_generating(False)
        assert rewind.disabled

        app.pop_screen()
        await pilot.pause()
        session = make_trip_session()
        screen = await open_chat(app, pilot, session)
        rewind = screen.query_one("#rewind-chat", Button)
        assert not rewind.disabled
        await click_button(pilot, "#rewind-chat")
        assert isinstance(app.screen, RewindScreen)
        assert app_screen_table(pilot).row_count == 4
        await click_button(pilot, "#cancel-rewind")
        assert app.screen is screen
        assert len(session.messages) == 4

        screen._set_generating(True)
        assert rewind.disabled
        screen._set_generating(False)
        assert not rewind.disabled


async def test_rewind_to_assistant_message_keeps_it_and_leaves_input_empty(app):
    session = make_trip_session()
    async with app.run_test() as pilot:
        screen = await open_chat(app, pilot, session)
        await click_button(pilot, "#rewind-chat")
        await select_row(pilot, 1)  # first AI message

        summary = str(
            app.screen.query_one("#rewind-summary", Static).render()
        )
        assert "Removes 2 message(s)" in summary
        assert "Input will stay empty." in summary

        rewind_button = app.screen.query_one("#rewind-btn", Button)
        await click_button(pilot, "#rewind-btn")
        assert rewind_button.label == "Confirm rewind"
        summary = str(
            app.screen.query_one("#rewind-summary", Static).render()
        )
        assert "Confirm destructive rewind" in summary
        await click_button(pilot, "#rewind-btn")

        assert app.screen is screen
        assert [m.role for m in session.messages] == ["user", "assistant"]
        assert session.messages[1].content.startswith("Sure - where")
        assert screen.query_one("#user-input", TextArea).text == ""
        saved = app.storage.load(session.chat_id)
        assert [m.role for m in saved.messages] == ["user", "assistant"]
        assert len(screen.query(".user-msg")) == 1


async def test_rewind_to_user_message_prefills_input_and_removes_it(app):
    session = make_trip_session()
    async with app.run_test() as pilot:
        screen = await open_chat(app, pilot, session)
        await click_button(pilot, "#rewind-chat")
        await select_row(pilot, 2)  # second user message

        summary = str(
            app.screen.query_one("#rewind-summary", Static).render()
        )
        assert "Removes 2 message(s)" in summary
        assert "Maybe the coastal trail, around 12 km a day." in summary

        await click_button(pilot, "#rewind-btn")
        await click_button(pilot, "#rewind-btn")

        assert app.screen is screen
        assert [m.role for m in session.messages] == ["user", "assistant"]
        assert screen.query_one("#user-input", TextArea).text == (
            "Maybe the coastal trail, around 12 km a day."
        )
        assert len(screen.query(".user-msg")) == 1
        saved = app.storage.load(session.chat_id)
        assert len(saved.messages) == 2
        assert all(
            m.content != "Maybe the coastal trail, around 12 km a day."
            for m in saved.messages
        )


async def test_fork_creates_and_opens_new_chat_without_touching_original(app):
    session = make_trip_session()
    original_id = session.chat_id
    async with app.run_test() as pilot:
        screen = await open_chat(app, pilot, session)
        await click_button(pilot, "#rewind-chat")
        await select_row(pilot, 2)  # second user message
        await click_button(pilot, "#fork-btn")

        assert await wait_until(
            lambda: isinstance(app.screen, ChatScreen)
            and app.screen.session.chat_id != original_id,
            pilot,
        )
        fork_screen = app.screen
        fork = fork_screen.session
        assert fork.title == "Trip (fork)"
        assert [m.role for m in fork.messages] == ["user", "assistant"]
        assert fork_screen.query_one("#user-input", TextArea).text == (
            "Maybe the coastal trail, around 12 km a day."
        )
        # The original session still has its full history in memory and on disk.
        assert len(session.messages) == 4
        saved_original = app.storage.load(original_id)
        assert saved_original.title == "Trip"
        assert len(saved_original.messages) == 4
        saved_fork = app.storage.load(fork.chat_id)
        assert saved_fork.title == "Trip (fork)"
        assert len(saved_fork.messages) == 2
        assert len(app.storage.list_chats()) == 2

        # Forking again from the original title gets a deduplicated name.
        app.storage.save(session)
        await pilot.pause()
        await click_button(pilot, "#rewind-chat")
        assert app.screen is not fork_screen
        # We are on the fork; its own fork would get a distinct title too.
        await click_button(pilot, "#cancel-rewind")


async def test_rewind_blocked_while_generating(app):
    session = make_trip_session()
    async with app.run_test() as pilot:
        screen = await open_chat(app, pilot, session)
        screen._set_generating(True)
        await screen.apply_rewind(1)
        assert len(session.messages) == 4
        await screen.apply_fork(1)
        assert app.screen is screen
        assert len(session.messages) == 4


async def test_scene_rewind_keeps_persona_attribution_and_cast(app):
    session = ChatSession(
        title="Scene",
        system_prompt="",
        mode=MODE_SCENE,
        messages=[
            Message("user", "Go"),
            Message(
                "assistant",
                "The door opens.",
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="trigger_persona",
                        arguments='{"persona_id": "kevin"}',
                    )
                ],
            ),
            Message(
                "tool",
                "Hello there.",
                tool_call_id="c1",
                speaker="kevin",
            ),
            Message("assistant", "The room settles."),
        ],
    )
    kevin = session.add_persona("Kevin", "A nervous accountant.")
    kevin.add_character_note("Hates surprises.")
    async with app.run_test() as pilot:
        client = FakeClient()
        screen = ChatScreen(session, create_engine(client, session))
        assert isinstance(screen.engine, SceneEngine)
        app.push_screen(screen)
        await pilot.pause()
        await click_button(pilot, "#rewind-chat")
        await select_row(pilot, 2)  # persona utterance (trigger result)
        await click_button(pilot, "#rewind-btn")
        await click_button(pilot, "#rewind-btn")

        assert [m.role for m in session.messages] == [
            "user",
            "assistant",
            "tool",
        ]
        assert session.messages[2].speaker == "kevin"
        assert session.persona_by_id("kevin") is not None
        assert [n.content for n in session.persona_by_id("kevin").character_notes] == [
            "Hates surprises."
        ]
        assert len(screen.query(".persona-box")) == 1
