"""Scene-mode UI tests: setup editor, speaker-attributed streaming, butt-ins,
graceful stop, and reload rendering."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from textual.widgets import Collapsible, Input, Markdown, Select, Static, TextArea

from kudos.config import Settings
from kudos.core.scene import INTERRUPTION_FACT, SILENCE_MARKER, SceneEngine
from kudos.core.session import MODE_SCENE, ChatSession, Message, ToolCall
from kudos.llm.events import ContentDelta, ToolCallDelta
from kudos.ui.screens.chat_screen import ChatScreen
from kudos.ui.screens.menu_screen import MenuScreen
from kudos.ui.screens.setup_screen import SceneEditorDialog, SetupScreen
from tests.conftest import FakeClient
from tests.test_ui import KudosTestApp, wait_until

import pytest


@pytest.fixture
def app(tmp_path):
    return KudosTestApp(tmp_path / "chats")


def make_scene_session(title: str = "Rooftop scene") -> ChatSession:
    session = ChatSession(title=title, system_prompt="", mode=MODE_SCENE)
    session.add_persona("Kevin", "A nervous accountant.")
    return session


def trigger_delta(call_id: str, persona_id: str = "kevin", index: int = 0) -> ToolCallDelta:
    return ToolCallDelta(
        index=index,
        call_id=call_id,
        name="trigger_persona",
        arguments=json.dumps({"persona_id": persona_id}),
    )


class GatedClient:
    """FakeClient variant that blocks after the first delta of its first stream.

    Stands in for a slow server: the UI has a delta on screen and the engine
    is mid-round, so the test can butt in or press Stop while generation runs.
    """

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.responses: list[list[Any]] = []
        self.gate = asyncio.Event()
        self.started = asyncio.Event()

    def queue_stream(self, events: list[Any]) -> None:
        self.responses.append(list(events))

    async def stream(self, messages, *, tools=None):
        self.calls.append({"kind": "stream", "messages": list(messages), "tools": tools})
        response = self.responses.pop(0)
        for position, event in enumerate(response):
            yield event
            if len(self.calls) == 1 and position == 0:
                self.started.set()
                await self.gate.wait()

    async def complete(self, messages, *, tools=None):
        self.calls.append({"kind": "complete", "messages": list(messages), "tools": tools})
        return "done"

    async def aclose(self) -> None:
        """ChatScreen closes its client on unmount."""


def markdown_sources(screen: ChatScreen, selector: str) -> list[str]:
    return [
        str(getattr(widget, "_markdown", ""))
        for widget in screen.query(f"#chat-container {selector}")
    ]


# -- setup: the scene editor ------------------------------------------------------


async def test_setup_scene_mode_swaps_in_the_scene_editor(app):
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        # 1:1 mode is the default: prompt widgets visible, scene button hidden.
        assert app.screen.query_one("#prompt-section").display
        assert not app.screen.query_one("#scene-settings-btn").display

        app.screen.query_one("#mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        assert not app.screen.query_one("#prompt-section").display
        assert app.screen.query_one("#scene-settings-btn").display


async def test_scene_editor_creates_cast_and_prompt(app):
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        app.screen.query_one("#mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        await pilot.click("#scene-settings-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorDialog), pilot)

        dialog = app.screen
        dialog.query_one("#scene-prompt", TextArea).load_text("A rooftop party in the rain.")
        dialog.query_one("#persona-name", Input).value = "Maya"
        dialog.query_one("#persona-description", Input).value = "A sharp-tongued journalist."
        await pilot.click("#persona-add-btn")
        await pilot.pause()
        # The cast list shows the new persona with its description.
        cast = str(dialog.query_one("#persona-list", Static).render())
        assert "Maya" in cast and "sharp-tongued journalist" in cast

        await pilot.click("#scene-done")
        assert await wait_until(lambda: isinstance(app.screen, SetupScreen), pilot)
        # The edited draft is kept; starting produces a scene chat.
        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        assert isinstance(screen.engine, SceneEngine)
        assert screen.session.is_scene()
        assert screen.session.scene_prompt == "A rooftop party in the rain."
        maya = screen.session.persona_by_id("maya")
        assert maya is not None and maya.name == "Maya"
        kevin = screen.session.persona_by_id("kevin")
        assert kevin is None  # only the upfront cast; the Narrator adds more later


async def test_scene_editor_cancel_discards_changes(app):
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        app.screen.query_one("#mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        await pilot.click("#scene-settings-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorDialog), pilot)
        dialog = app.screen
        dialog.query_one("#persona-name", Input).value = "Ghost"
        await pilot.click("#persona-add-btn")
        await pilot.pause()
        await pilot.press("escape")  # cancel discards the draft
        assert await wait_until(lambda: isinstance(app.screen, SetupScreen), pilot)
        assert app.screen._scene_draft.personas == []


# -- live streaming: speaker attribution --------------------------------------------


async def test_scene_streaming_renders_persona_blocks(app):
    session = make_scene_session()
    client = FakeClient()
    client.queue_stream([ContentDelta("Kevin steps forward."), trigger_delta("c1")])
    client.queue_stream([ContentDelta("Hello everyone.")])
    client.queue_stream([ContentDelta("The room settles.")])
    engine = SceneEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Begin.")
        await pilot.press("ctrl+enter")
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done, "scene turn did not finish"

        # The persona's speech is its own block, labelled with the name.
        persona_blocks = markdown_sources(app.screen, ".persona-msg")
        assert len(persona_blocks) == 1
        assert "**Kevin:**" in persona_blocks[0]
        assert "Hello everyone." in persona_blocks[0]
        # Narrator narration stays in assistant blocks.
        assistant_blocks = markdown_sources(app.screen, ".assistant-msg")
        assert any("Kevin steps forward." in text for text in assistant_blocks)
        assert any("The room settles." in text for text in assistant_blocks)
        # The trigger shows as a collapsed entry with a scene-aware title.
        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 1
        assert entries[0].title == "Persona given the floor"
        assert entries[0].collapsed


# -- butt-ins ------------------------------------------------------------------------


async def test_scene_butt_in_is_queued_and_delivered(app):
    session = make_scene_session()
    client = GatedClient()
    # Round 1 blocks after its first delta; round 2 wraps up once the
    # butt-in has been delivered.
    client.queue_stream([ContentDelta("The scene unfolds.")])
    client.queue_stream([ContentDelta("Kevin looks at you.")])
    engine = SceneEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Begin.")
        await pilot.press("ctrl+enter")
        assert await wait_until(lambda: client.started.is_set(), pilot)
        await pilot.pause()
        assert app.screen._generating

        # Butt in while generation runs: shown immediately, queued in engine.
        app.screen.query_one("#user-input").insert("Actually, freeze.")
        await pilot.press("ctrl+enter")
        await pilot.pause()
        assert engine.has_queued_messages
        assert app.screen.query_one("#user-input").text == ""
        queued = markdown_sources(app.screen, ".user-msg")
        assert any("Actually, freeze." in text and "queued" in text for text in queued)
        # The butt-in did not start a second turn.
        assert len(client.calls) == 1

        client.gate.set()
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done, "scene turn did not finish after the butt-in"

        # The queued message reached the transcript before the last round.
        users = [m.content for m in session.messages if m.role == "user"]
        assert users == ["Begin.", "Actually, freeze."]
        assert session.messages[-1].content == "Kevin looks at you."
        assert len(client.calls) == 2


# -- graceful stop ---------------------------------------------------------------------


async def test_scene_stop_keeps_output_and_records_the_fact(app):
    session = make_scene_session()
    client = GatedClient()
    client.queue_stream([ContentDelta("The tension rises."), ContentDelta(" and rises.")])
    engine = SceneEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Begin.")
        await pilot.press("ctrl+enter")
        assert await wait_until(lambda: client.started.is_set(), pilot)
        await pilot.pause()
        # The Stop button is live during generation.
        assert not app.screen.query_one("#stop-btn").disabled

        await pilot.press("ctrl+s")
        # The engine is blocked mid-stream; the stop takes effect at the next
        # event boundary, so release the gate to let the stream continue.
        client.gate.set()
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done, "scene turn did not finish after Stop"

        # Graceful: no rollback, partial output kept, fact recorded.
        assert session.messages[0].role == "user"
        assert session.interruption_facts == [INTERRUPTION_FACT]
        assistant_messages = [m for m in session.messages if m.role == "assistant"]
        assert [m.content for m in assistant_messages] == ["The tension rises."]
        # Not the 1:1 cancellation path: no "interrupted" system message.
        assert not any("interrupted" in text.lower() for text in markdown_sources(app.screen, ".system-msg"))
        # The chat was auto-saved with the fact; a reload keeps it.
        saved = app.storage.load(session.chat_id)
        assert saved.interruption_facts == [INTERRUPTION_FACT]
        assert app.screen.query_one("#stop-btn").disabled


# -- reload rendering --------------------------------------------------------------------


async def test_scene_reload_renders_attribution_and_silence(app):
    session = make_scene_session("Reload scene")
    session.messages = [
        Message("user", "Begin."),
        Message(
            "assistant",
            "",
            tool_calls=[
                ToolCall(id="c1", name="trigger_persona", arguments='{"persona_id": "kevin"}')
            ],
        ),
        Message("tool", SILENCE_MARKER, tool_call_id="c1", speaker="kevin"),
        Message(
            "assistant",
            "Kevin says nothing, so the night goes on.",
            tool_calls=[
                ToolCall(id="c2", name="trigger_persona", arguments='{"persona_id": "kevin"}')
            ],
        ),
        Message("tool", "I brought wine.", tool_call_id="c2", speaker="kevin"),
        Message("assistant", "Everyone raises a glass."),
    ]
    engine = SceneEngine(FakeClient(), session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()

        # Both triggers render as collapsed entries...
        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 2
        assert all(entry.title == "Persona given the floor" for entry in entries)
        # ...Kevin's silence as a system line...
        system_texts = markdown_sources(app.screen, ".system-msg")
        assert any("**Kevin** stays silent." in text for text in system_texts)
        # ...and his utterance as a labelled persona block.
        persona_blocks = markdown_sources(app.screen, ".persona-msg")
        assert len(persona_blocks) == 1
        assert "**Kevin:**" in persona_blocks[0] and "I brought wine." in persona_blocks[0]
        # Narrator text renders as assistant blocks.
        assistant_blocks = markdown_sources(app.screen, ".assistant-msg")
        assert any("Everyone raises a glass." in text for text in assistant_blocks)