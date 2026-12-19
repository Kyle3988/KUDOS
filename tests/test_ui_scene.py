"""Scene-mode UI tests: setup editor, speaker-attributed streaming, butt-ins,
graceful stop, and reload rendering."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from textual.widgets import Collapsible, Input, Markdown, Select, Static, TextArea

from kudos.config import ScenePersona, Settings
from kudos.core.scene import INTERRUPTION_FACT, SILENCE_MARKER, SceneEngine
from kudos.core.session import MODE_CHAT, MODE_SCENE, ChatSession, Message, ToolCall
from kudos.llm.events import ContentDelta, ToolCallDelta
from kudos.ui.screens.chat_screen import ChatScreen
from kudos.ui.screens.menu_screen import MenuScreen
from kudos.ui.screens.scene_editor_screen import SceneEditorScreen
from kudos.ui.screens.settings_screen import SettingsScreen
from kudos.ui.screens.setup_screen import SetupScreen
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


def transcript_layout(screen: ChatScreen) -> list[str]:
    """Ordered descriptor of direct chat children for live/reload parity."""
    container = screen.query_one("#chat-container")
    layout: list[str] = []
    for child in container.children:
        if isinstance(child, Collapsible):
            layout.append(f"tool:{child.title}")
        elif "speaker-box" in child.classes:
            title = str(child.query_one(".speaker-title", Static).render())
            markdown = child.query_one(Markdown)
            content = str(getattr(markdown, "_markdown", "")).strip()
            layout.append(f"speaker:{title}:{content}")
        elif isinstance(child, Markdown):
            content = str(getattr(child, "_markdown", "")).strip()
            if "user-msg" in child.classes:
                layout.append(f"user:{content}")
            elif "system-msg" in child.classes:
                layout.append(f"system:{content}")
            else:
                layout.append(f"markdown:{content}")
    return layout


# -- settings: the scene editor page ------------------------------------------------


async def test_settings_scene_editor_saves_scene_config(app, monkeypatch):
    """The page under Settings saves prompt, mode, and personas."""
    import kudos.ui.app as app_module

    saved: list[Settings] = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)

        editor = app.screen
        # 1:1 is the default: the persona section is hidden.
        assert editor.query_one("#scene-mode-select", Select).value == MODE_CHAT
        assert not editor.query_one("#persona-section").display
        # Switching to Scene reveals the persona add/list section.
        editor.query_one("#scene-mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        assert editor.query_one("#persona-section").display

        editor.query_one("#scene-editor-prompt", TextArea).load_text(
            "A rooftop party in the rain."
        )
        editor.query_one("#persona-name", Input).value = "Maya"
        editor.query_one("#persona-description", Input).value = "A sharp-tongued journalist."
        await pilot.click("#persona-add-btn")
        await pilot.pause()
        cast = str(editor.query_one("#persona-list", Static).render())
        assert "Maya" in cast and "sharp-tongued journalist" in cast

        await pilot.click("#scene-save-btn")
        await pilot.pause()
        assert len(saved) == 1
        assert app.settings.mode == MODE_SCENE
        assert app.settings.scene_prompt == "A rooftop party in the rain."
        assert app.settings.scene_personas == [
            ScenePersona("Maya", "A sharp-tongued journalist.")
        ]


async def test_scene_editor_saves_in_11_mode_preserving_personas(app, monkeypatch):
    """Saving works in 1:1 mode too; hidden personas are preserved."""
    import kudos.ui.app as app_module

    saved: list[Settings] = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(
        mode=MODE_SCENE,
        scene_prompt="Old prompt.",
        scene_personas=[ScenePersona("Kevin", "A nervous accountant.")],
    )
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)

        editor = app.screen
        assert editor.query_one("#persona-section").display
        assert "Kevin" in str(editor.query_one("#persona-list", Static).render())
        # Toggle to 1:1 and save without touching the hidden cast.
        editor.query_one("#scene-mode-select", Select).value = MODE_CHAT
        await pilot.pause()
        assert not editor.query_one("#persona-section").display
        editor.query_one("#scene-editor-prompt", TextArea).load_text(
            "You are a helpful companion."
        )
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        assert len(saved) == 1
        assert app.settings.mode == MODE_CHAT
        assert app.settings.scene_prompt == "You are a helpful companion."
        assert app.settings.scene_personas == [
            ScenePersona("Kevin", "A nervous accountant.")
        ]


async def test_settings_save_preserves_scene_config(app, monkeypatch):
    """Saving endpoint/model fields must not wipe the scene template."""
    import kudos.ui.app as app_module

    saved: list[Settings] = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    app.settings = Settings(
        mode=MODE_SCENE,
        scene_prompt="Scene prompt.",
        scene_personas=[ScenePersona("Maya", "A journalist.")],
    )
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        app.screen.query_one("#model", Input).value = "new-model"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert len(saved) == 1
        assert app.settings.model == "new-model"
        assert app.settings.mode == MODE_SCENE
        assert app.settings.scene_prompt == "Scene prompt."
        assert app.settings.scene_personas == [ScenePersona("Maya", "A journalist.")]


# -- setup follows the saved scene config -----------------------------------------


async def test_setup_follows_saved_scene_config(app):
    app.settings = Settings(
        mode=MODE_SCENE,
        scene_prompt="A rooftop party in the rain.",
        scene_personas=[ScenePersona("Maya", "A sharp-tongued journalist.")],
    )
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        # Scene mode hides the 1:1 prompt widgets and shows a scene summary.
        assert not app.screen.query_one("#prompt-section").display
        assert app.screen.query_one("#scene-summary").display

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
        assert screen.session.persona_by_id("kevin") is None


async def test_setup_11_mode_uses_saved_system_prompt(app):
    app.settings = Settings(mode=MODE_CHAT, scene_prompt="Saved companion prompt.")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        assert app.screen.query_one("#prompt-section").display
        assert not app.screen.query_one("#scene-summary").display
        assert app.screen.query_one("#prompt-area", TextArea).text.strip() == (
            "Saved companion prompt."
        )
        assert app.screen.query_one("#preset-select", Select).value == "Custom"

        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        assert not isinstance(screen.engine, SceneEngine)
        assert screen.session.mode == MODE_CHAT
        assert screen.session.system_prompt == "Saved companion prompt."


async def test_scene_chat_manual_save_persists_scene(app):
    """Scene chats save like 1:1 chats, keeping mode, prompt, and cast."""
    session = make_scene_session("Saved scene")
    session.scene_prompt = "Rain on the glass."
    engine = SceneEngine(FakeClient(), session)
    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        await pilot.click("#save-chat")
        await pilot.pause()
        loaded = app.storage.load(session.chat_id)
        assert loaded.is_scene()
        assert loaded.scene_prompt == "Rain on the glass."
        assert loaded.persona_by_id("kevin") is not None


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

        # The persona's speech is its own titled block, without repeating the
        # name in the body.
        persona_blocks = markdown_sources(app.screen, ".persona-msg")
        assert len(persona_blocks) == 1
        assert "Hello everyone." in persona_blocks[0]
        titles = [str(widget.render()) for widget in app.screen.query(".persona-box .speaker-title")]
        assert titles == ["Kevin"]
        # Narrator narration stays in titled assistant boxes.
        assistant_blocks = markdown_sources(app.screen, ".assistant-msg")
        assert any("Kevin steps forward." in text for text in assistant_blocks)
        assert any("The room settles." in text for text in assistant_blocks)
        narrator_titles = [
            str(widget.render())
            for widget in app.screen.query(".narrator-box .speaker-title")
        ]
        assert narrator_titles and set(narrator_titles) == {"Narrator"}
        assert app.screen.query(".persona-box") and app.screen.query(".narrator-box")
        # The trigger shows as a collapsed entry with a scene-aware title.
        entries = list(app.screen.query("#chat-container Collapsible"))
        assert len(entries) == 1
        assert entries[0].title == "Persona given the floor"
        assert entries[0].collapsed


async def test_scene_persona_tool_entries_live_and_reload_parity(app):
    session = make_scene_session()
    client = FakeClient()
    client.queue_stream([ContentDelta("Kevin steps forward."), trigger_delta("c1")])
    client.queue_stream(
        [
            ToolCallDelta(
                index=0,
                call_id="p1",
                name="create_entry",
                arguments=json.dumps(
                    {
                        "kind": "character_note",
                        "title": "Debt",
                        "content": "Kevin owes the firm money.",
                    }
                ),
            ),
            ToolCallDelta(
                index=1,
                call_id="p2",
                name="create_entry",
                arguments=json.dumps(
                    {
                        "kind": "memory",
                        "title": "Promise",
                        "content": "Kevin promised to repay it.",
                    }
                ),
            ),
        ]
    )
    client.queue_stream([ContentDelta("I owe them.")])
    client.queue_stream([ContentDelta("The room settles.")])
    engine = SceneEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        app.screen.query_one("#user-input").insert("Begin.")
        await pilot.press("ctrl+enter")
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done, "scene turn did not finish"

        live_layout = transcript_layout(app.screen)
        entries = list(app.screen.query("#chat-container Collapsible"))
        assert [entry.title for entry in entries] == [
            "Persona given the floor",
            "Kevin: Entry created",
            "Kevin: Entry created",
        ]
        assert entries[0].collapsed and entries[1].collapsed and entries[2].collapsed
        # Expanding a persona tool entry shows its arguments and result.
        entries[1].collapsed = False
        await pilot.pause()
        entry_text = str(entries[1].query_one(".tool-body", Static).render())
        assert "Tool: create_entry" in entry_text
        assert "Kevin owes the firm money." in entry_text
        assert "Created character note 'Debt'." in entry_text
        # Persona-owned memory saves are not chat-level MemorySaved notices.
        assert markdown_sources(app.screen, ".system-msg") == []
        assert live_layout == [
            "user:**You:**\nBegin.",
            "speaker:Narrator:Kevin steps forward.",
            "tool:Persona given the floor",
            "tool:Kevin: Entry created",
            "tool:Kevin: Entry created",
            "speaker:Kevin:I owe them.",
            "speaker:Narrator:The room settles.",
        ]

        # Reload from disk reconstructs the same entries, attribution, and order.
        app.storage.save(session)
        loaded = app.storage.load(session.chat_id)
        reloaded_engine = SceneEngine(FakeClient(), loaded)
        app.push_screen(ChatScreen(loaded, reloaded_engine))
        reloaded = await wait_until(
            lambda: app.screen.engine is reloaded_engine, pilot
        )
        assert reloaded
        assert transcript_layout(app.screen) == live_layout
        reloaded_entries = list(app.screen.query("#chat-container Collapsible"))
        assert [entry.title for entry in reloaded_entries] == [
            "Persona given the floor",
            "Kevin: Entry created",
            "Kevin: Entry created",
        ]
        assert all(entry.collapsed for entry in reloaded_entries)
        reloaded_entries[1].collapsed = False
        await pilot.pause()
        reloaded_text = str(reloaded_entries[1].query_one(".tool-body", Static).render())
        assert "Kevin owes the firm money." in reloaded_text
        assert "Created character note 'Debt'." in reloaded_text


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
        # ...and his utterance as a titled persona block.
        persona_blocks = markdown_sources(app.screen, ".persona-msg")
        assert len(persona_blocks) == 1
        assert "I brought wine." in persona_blocks[0]
        titles = [str(widget.render()) for widget in app.screen.query(".persona-box .speaker-title")]
        assert titles == ["Kevin"]
        # Narrator text renders as titled assistant boxes.
        assistant_blocks = markdown_sources(app.screen, ".assistant-msg")
        assert any("Everyone raises a glass." in text for text in assistant_blocks)
        narrator_titles = [
            str(widget.render())
            for widget in app.screen.query(".narrator-box .speaker-title")
        ]
        assert narrator_titles and set(narrator_titles) == {"Narrator"}