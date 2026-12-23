"""Scene-mode UI tests: setup editor, speaker-attributed streaming, butt-ins,
graceful stop, reload rendering, and the v2.2.0 AI-speaks-first opening."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from textual.widgets import (
    Button,
    Collapsible,
    Input,
    Markdown,
    Select,
    Static,
    Switch,
    TextArea,
)

from kudos.config import ScenePersona, Settings
from kudos.core.engine import ChatEngine
from kudos.core.scene import INTERRUPTION_FACT, SILENCE_MARKER, SceneEngine
from kudos.core.session import MODE_CHAT, MODE_SCENE, ChatSession, Message, ToolCall
from kudos.core.templates import (
    ChatTemplate,
    list_templates,
    save_template,
    template_by_name,
)
from kudos.llm.events import (
    ContentDelta,
    MemorySaved,
    ReasoningDelta,
    ToolActivity,
    ToolCallDelta,
)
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


# -- settings: the scene/template editor page -------------------------------------


async def click_in_view(pilot, screen, selector: str) -> None:
    """Scroll a widget into view, then click it.

    The template editor form scrolls on short terminals, so buttons below
    the fold must be scrolled into view first, exactly like a real user's
    mouse wheel would.
    """
    widget = screen.query_one(selector)
    widget.scroll_visible(animate=False)
    await pilot.pause()
    # A just-pressed Button ignores clicks during its 0.2s "-active"
    # animation (Textual's built-in debounce). Wait it out so rapid
    # consecutive clicks on the same button both register.
    for _ in range(10):
        if not widget.has_class("-active"):
            break
        await pilot.pause(0.05)
    await pilot.click(selector)


async def test_scene_editor_creates_and_saves_scene_template(app):
    """The page under Settings creates named Scene-mode templates."""
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)

        editor = app.screen
        select = editor.query_one("#template-select", Select)
        assert select.value == "Kudos default"
        # Bundled presets are read-only: editing controls are disabled.
        assert editor.query_one("#template-name", Input).disabled
        assert editor.query_one("#scene-editor-prompt", TextArea).read_only
        assert editor.query_one("#scene-save-btn", Button).disabled
        assert editor.query_one("#template-delete-btn", Button).disabled

        await pilot.click("#template-new-btn")
        await pilot.pause()
        assert select.value is Select.NULL
        assert not editor.query_one("#template-name", Input).disabled
        assert not editor.query_one("#scene-editor-prompt", TextArea).read_only
        assert editor.query_one("#scene-mode-select", Select).value == MODE_CHAT
        assert not editor.query_one("#persona-section").display

        # Switching to Scene reveals the cast section and requires no prompt.
        editor.query_one("#scene-mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        assert editor.query_one("#persona-section").display
        editor.query_one("#template-name", Input).value = "Rooftop"
        editor.query_one("#scene-editor-prompt", TextArea).load_text(
            "A rooftop party in the rain."
        )
        editor.query_one("#persona-name", Input).value = "Maya"
        editor.query_one("#persona-description", Input).value = "A sharp-tongued journalist."
        await click_in_view(pilot, editor, "#persona-add-btn")
        await pilot.pause()
        cast = str(editor.query_one("#persona-list", Static).render())
        assert "Maya" in cast and "sharp-tongued journalist" in cast
        assert editor.query_one("#persona-remove-select", Select).value is Select.NULL

        await pilot.click("#scene-save-btn")
        await pilot.pause()
        saved = template_by_name("Rooftop")
        assert saved is not None and not saved.builtin
        assert saved.mode == MODE_SCENE
        assert saved.prompt == "A rooftop party in the rain."
        assert saved.personas == [
            ScenePersona("Maya", "A sharp-tongued journalist.")
        ]
        assert editor.query_one("#template-select", Select).value == "Rooftop"
        assert editor.query_one("#template-name", Input).value == "Rooftop"
        assert not editor.query_one("#template-name", Input).disabled
        # Creating a template does not change the configured default.
        assert app.settings.default_template == "Kudos default"


async def test_scene_editor_duplicates_bundled_and_can_remove_personas(app):
    """A bundled preset becomes editable only via Duplicate."""
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen

        editor.query_one("#template-select", Select).value = "Spaceship AI"
        await pilot.pause()
        assert editor.query_one("#template-name", Input).disabled
        assert "wayward comet" in editor.query_one(
            "#scene-editor-prompt", TextArea
        ).text.lower()

        await pilot.click("#template-duplicate-btn")
        await pilot.pause()
        assert editor.query_one("#template-select", Select).value is Select.NULL
        name_input = editor.query_one("#template-name", Input)
        assert name_input.value == "Spaceship AI copy"
        assert not name_input.disabled
        assert "wayward comet" in editor.query_one(
            "#scene-editor-prompt", TextArea
        ).text.lower()

        name_input.value = "My Ship"
        editor.query_one("#scene-mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        editor.query_one("#persona-name", Input).value = "Kevin"
        editor.query_one("#persona-description", Input).value = "A nervous accountant."
        await click_in_view(pilot, editor, "#persona-add-btn")
        await pilot.pause()
        assert "Kevin" in str(editor.query_one("#persona-list", Static).render())

        # Removing a persona works via the remove selector.
        remove_select = editor.query_one("#persona-remove-select", Select)
        remove_select.value = "Kevin"
        await pilot.pause()
        assert not editor.query_one("#persona-remove-btn", Button).disabled
        await click_in_view(pilot, editor, "#persona-remove-btn")
        await pilot.pause()
        assert "Kevin" not in str(editor.query_one("#persona-list", Static).render())

        await pilot.click("#scene-save-btn")
        await pilot.pause()
        saved = template_by_name("My Ship")
        assert saved is not None
        assert saved.mode == MODE_SCENE
        assert saved.personas == []
        # The bundled source preset is untouched and still read-only.
        bundled = template_by_name("Spaceship AI")
        assert bundled is not None and bundled.builtin
        assert "wayward comet" in bundled.prompt.lower()
        assert template_by_name("Spaceship AI copy") is None


async def test_scene_editor_renames_and_deletes_templates_updates_default(app):
    """Saving a rename follows default_template; deleting falls back safely."""
    save_template(
        ChatTemplate(
            name="Old Scene",
            mode=MODE_SCENE,
            prompt="Rain on the glass.",
            personas=[ScenePersona("Maya", "A journalist.")],
        )
    )
    app.settings = Settings(default_template="Old Scene")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen
        assert editor.query_one("#template-select", Select).value == "Old Scene"
        assert editor.query_one("#scene-mode-select", Select).value == MODE_SCENE

        editor.query_one("#template-name", Input).value = "Renamed Scene"
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        assert template_by_name("Old Scene") is None
        renamed = template_by_name("Renamed Scene")
        assert renamed is not None
        assert renamed.mode == MODE_SCENE and renamed.personas == [
            ScenePersona("Maya", "A journalist.")
        ]
        assert app.settings.default_template == "Renamed Scene"
        assert editor.query_one("#template-select", Select).value == "Renamed Scene"

        # Deleting the default template falls back to Kudos default.
        await pilot.click("#template-delete-btn")
        await pilot.pause()
        assert template_by_name("Renamed Scene") is None
        assert app.settings.default_template == "Kudos default"
        assert editor.query_one("#template-select", Select).value == "Kudos default"
        assert editor.query_one("#template-name", Input).disabled


async def test_scene_editor_rejects_invalid_templates(app):
    """Empty names, empty 1:1 prompts, and bundled names fail with a notice."""
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen

        await pilot.click("#template-new-btn")
        await pilot.pause()
        editor.query_one("#template-name", Input).value = "   "
        editor.query_one("#scene-editor-prompt", TextArea).load_text("Prompt.")
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        assert list(template for template in list_templates() if not template.builtin) == []

        editor.query_one("#template-name", Input).value = "Kudos default"
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        assert list(template for template in list_templates() if not template.builtin) == []

        editor.query_one("#template-name", Input).value = "No Prompt"
        editor.query_one("#scene-editor-prompt", TextArea).load_text("   ")
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        assert template_by_name("No Prompt") is None


async def test_scene_editor_preserves_cast_when_switching_to_chat_mode(app):
    """Hidden Scene cast survives switching a user template to 1:1 and back."""
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen

        await pilot.click("#template-new-btn")
        await pilot.pause()
        editor.query_one("#template-name", Input).value = "Switchable"
        editor.query_one("#scene-mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        editor.query_one("#scene-editor-prompt", TextArea).load_text("A stage.")
        editor.query_one("#persona-name", Input).value = "Maya"
        await click_in_view(pilot, editor, "#persona-add-btn")
        await pilot.pause()
        editor.query_one("#scene-mode-select", Select).value = MODE_CHAT
        await pilot.pause()
        assert not editor.query_one("#persona-section").display
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        saved = template_by_name("Switchable")
        assert saved is not None
        assert saved.mode == MODE_CHAT
        assert saved.personas == [ScenePersona("Maya", "")]


async def test_settings_save_preserves_template_default(app, monkeypatch):
    """Saving endpoint/model fields must keep the selected default template."""
    import kudos.ui.app as app_module

    saved: list[Settings] = []
    monkeypatch.setattr(app_module, "save_settings", lambda s: saved.append(s))
    save_template(
        ChatTemplate(
            name="Saved Scene",
            mode=MODE_SCENE,
            prompt="Scene prompt.",
            personas=[ScenePersona("Maya", "A journalist.")],
        )
    )
    app.settings = Settings(default_template="Saved Scene")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        app.screen.query_one("#model", Input).value = "new-model"
        await pilot.click("#save-btn")
        await pilot.pause()
        assert len(saved) == 1
        assert app.settings.model == "new-model"
        assert app.settings.default_template == "Saved Scene"
        assert template_by_name("Saved Scene") is not None


async def test_settings_refreshes_templates_after_editor(app):
    """Returning from the editor refreshes Settings' default-template choices."""
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen
        await pilot.click("#template-new-btn")
        await pilot.pause()
        editor.query_one("#template-name", Input).value = "Fresh Template"
        editor.query_one("#scene-editor-prompt", TextArea).load_text("Fresh prompt.")
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        await pilot.click("#scene-back-btn")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        select = app.screen.query_one("#default-template-select", Select)
        values = [value for _, value in select._options if value is not Select.NULL]
        assert "Fresh Template" in values


async def test_scene_editor_layout_no_overlaps_or_dead_space(app):
    """v1.6.1 regression: rows fit their widgets, labels stay readable, and
    the prompt textarea absorbs leftover space instead of leaving a dead band
    above the Save/Back row. Since v2.2.0 the Opening section sits between
    the prompt and the buttons, so the dead band is measured up to it."""
    app.settings = Settings()
    # Tall enough that the whole form (prompt + opening section) fits without
    # scrolling, so the dead-band measurement is meaningful.
    async with app.run_test(size=(100, 36)) as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen

        # The name input keeps its natural 3-line height and no longer
        # overflows into the prompt label/box below it.
        name_region = editor.query_one("#template-name").region
        prompt_region = editor.query_one("#scene-editor-prompt").region
        assert name_region.height == 3
        assert name_region.y + name_region.height <= prompt_region.y

        # Buttons keep the standard bordered 3-line look (labels not squashed).
        for selector in (
            "#template-new-btn",
            "#template-duplicate-btn",
            "#template-delete-btn",
            "#scene-save-btn",
            "#scene-back-btn",
        ):
            assert editor.query_one(selector, Button).region.height == 3

        # Persona rows never overlap each other, and a multi-persona cast is
        # not clipped to a single line. The bundled preset is read-only, so
        # start an editable draft first.
        await pilot.click("#template-new-btn")
        await pilot.pause()
        editor.query_one("#scene-mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        add_region = editor.query_one("#persona-add").region
        remove_region = editor.query_one("#persona-remove-row").region
        assert add_region.y + add_region.height <= remove_region.y
        for name, description in (("Maya", "A journalist."), ("Kevin", "An accountant.")):
            editor.query_one("#persona-name", Input).value = name
            editor.query_one("#persona-description", Input).value = description
            await click_in_view(pilot, editor, "#persona-add-btn")
        cast = str(editor.query_one("#persona-list", Static).render())
        assert "Maya" in cast and "Kevin" in cast
        assert editor.query_one("#persona-list").region.height == 2

        # No dead band: in 1:1 mode the prompt expands to sit right above the
        # opening section, and the opening switch row right above the button
        # row (at most the 1-line margins between them).
        editor.query_one("#scene-mode-select", Select).value = MODE_CHAT
        await pilot.pause()
        # Hiding the cast section re-lays out the form on the app's refresh
        # cycle (real-time based); wait until the prompt's region settles.
        previous = None
        for _ in range(40):
            await pilot.pause(0.05)
            region = editor.query_one("#scene-editor-prompt").region
            if region == previous:
                break
            previous = region
        prompt_region = editor.query_one("#scene-editor-prompt").region
        label_region = editor.query_one("#opening-section Label").region
        opening_region = editor.query_one("#opening-row").region
        buttons_region = editor.query_one("#scene-editor-buttons").region
        assert prompt_region.height >= 5
        assert 0 <= label_region.y - (prompt_region.y + prompt_region.height) <= 1
        assert 0 <= buttons_region.y - (opening_region.y + opening_region.height) <= 1


# -- setup follows the selected template ------------------------------------------


async def test_setup_starts_scene_chat_from_selected_template(app):
    save_template(
        ChatTemplate(
            name="Rooftop",
            mode=MODE_SCENE,
            prompt="A rooftop party in the rain.",
            personas=[ScenePersona("Maya", "A sharp-tongued journalist.")],
        )
    )
    app.settings = Settings(default_template="Rooftop")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        select = app.screen.query_one("#template-select", Select)
        assert select.value == "Rooftop"
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "Mode: Scene" in preview
        assert "A rooftop party in the rain." in preview
        assert "Maya" in preview and "sharp-tongued journalist" in preview
        assert not app.screen.query("#prompt-area") and not app.screen.query("TextArea")

        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        assert isinstance(screen.engine, SceneEngine)
        assert screen.session.is_scene()
        assert screen.session.scene_prompt == "A rooftop party in the rain."
        assert screen.session.preset_name == "Rooftop"
        maya = screen.session.persona_by_id("maya")
        assert maya is not None and maya.name == "Maya"
        assert screen.session.persona_by_id("kevin") is None


async def test_setup_bundled_midnight_diner_starts_scene_with_cast(app):
    """The bundled Scene preset exposes its mode and starting cast."""
    app.settings = Settings(default_template="Midnight Diner")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        select = app.screen.query_one("#template-select", Select)
        assert select.value == "Midnight Diner"
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "Mode: Scene" in preview
        assert "June Calloway" in preview and "Wren" in preview
        assert "---" not in preview
        assert not app.screen.query("#prompt-area") and not app.screen.query("TextArea")

        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        assert isinstance(screen.engine, SceneEngine)
        assert screen.session.is_scene()
        assert screen.session.preset_name == "Midnight Diner"
        assert "Midnight Diner" in screen.session.scene_prompt
        assert "mode: scene" not in screen.session.scene_prompt.lower()
        assert [persona.name for persona in screen.session.personas] == [
            "June Calloway",
            "Marcus Bell",
            "Wren",
        ]
        assert all(persona.active for persona in screen.session.personas)


async def test_scene_editor_shows_bundled_scene_preset_read_only(app):
    """A bundled Scene preset loads its cast read-only and duplicates cleanly."""
    app.settings = Settings(default_template="Midnight Diner")
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen
        assert editor.query_one("#template-select", Select).value == "Midnight Diner"
        assert editor.query_one("#scene-mode-select", Select).value == MODE_SCENE
        assert editor.query_one("#template-name", Input).disabled
        assert editor.query_one("#scene-editor-prompt", TextArea).read_only
        cast = str(editor.query_one("#persona-list", Static).render())
        assert "June Calloway" in cast and "Wren" in cast

        await pilot.click("#template-duplicate-btn")
        await pilot.pause()
        assert editor.query_one("#template-name", Input).value == (
            "Midnight Diner copy"
        )
        assert not editor.query_one("#template-name", Input).disabled
        assert editor.query_one("#scene-mode-select", Select).value == MODE_SCENE
        cast = str(editor.query_one("#persona-list", Static).render())
        assert "June Calloway" in cast and "Wren" in cast
        assert template_by_name("Midnight Diner copy") is None


async def test_setup_scene_template_empty_prompt_uses_default_narrator(app):
    save_template(
        ChatTemplate(name="Empty Stage", mode=MODE_SCENE, prompt="", personas=[])
    )
    app.settings = Settings(default_template="Empty Stage")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "default Narrator prompt" in preview
        assert "Mode: Scene" in preview
        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        assert isinstance(app.screen.engine, SceneEngine)
        assert app.screen.session.scene_prompt == ""
        assert app.screen.session.preset_name == "Empty Stage"


async def test_setup_11_mode_uses_selected_template_prompt(app):
    save_template(
        ChatTemplate(
            name="Companion",
            mode=MODE_CHAT,
            prompt="Saved companion prompt.",
        )
    )
    app.settings = Settings(default_template="Companion")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        assert app.screen.query_one("#template-select", Select).value == "Companion"
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "Mode: 1:1 chat" in preview
        assert "Saved companion prompt." in preview

        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        assert not isinstance(screen.engine, SceneEngine)
        assert screen.session.mode == MODE_CHAT
        assert screen.session.system_prompt == "Saved companion prompt."
        assert screen.session.preset_name == "Companion"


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

        # Butt in while generation runs: the Send button stays clickable
        # (as "Queue") and the message is shown immediately, queued in engine.
        send_button = app.screen.query_one("#send-btn", Button)
        assert not send_button.disabled
        assert str(send_button.label) == "Queue"
        app.screen.query_one("#user-input").insert("Actually, freeze.")
        await pilot.click("#send-btn")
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


# -- extra-info toggle and activity indicator ------------------------------------


async def test_scene_extra_info_toggle_hides_tools_keeps_scene(app):
    """In Scene mode hiding extra info keeps persona speech/narration visible."""
    session = make_scene_session("Toggle scene")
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
            )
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
        assert done

        extras = list(app.screen.query(".extra-info"))
        assert [widget.title for widget in extras] == [
            "Persona given the floor",
            "Kevin: Entry created",
        ]
        assert all(not widget.display for widget in extras)
        # Main scene blocks remain visible: Narrator boxes and Kevin's speech.
        persona_boxes = list(app.screen.query(".persona-box"))
        assert len(persona_boxes) == 1
        assert persona_boxes[0].display
        assert any(
            "I owe them." in text for text in markdown_sources(app.screen, ".persona-msg")
        )
        narrator_boxes = list(app.screen.query(".narrator-box"))
        assert narrator_boxes and all(box.display for box in narrator_boxes)
        narrator_texts = markdown_sources(app.screen, ".assistant-msg")
        assert any("Kevin steps forward." in text for text in narrator_texts)
        assert any("The room settles." in text for text in narrator_texts)

        await pilot.pause(0.25)
        await pilot.click("#toggle-extra-info")
        await pilot.pause()
        assert all(widget.display for widget in extras)


async def test_scene_activity_indicator_uses_narrator_and_persona_names(app):
    """The indicator picks Narrator or the specific persona display name."""
    session = make_scene_session("Indicator scene")
    engine = SceneEngine(FakeClient(), session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine))
        await pilot.pause()
        screen = app.screen
        indicator = screen.query_one("#activity-indicator", Static)
        assert not indicator.display

        await screen._on_event(ReasoningDelta("Narrator ponders"))
        assert indicator.display
        assert str(indicator.render()) == "Narrator is thinking..."

        await screen._on_event(ContentDelta("The room shifts."))
        assert str(indicator.render()) == "Narrator is responding..."

        await screen._on_event(ReasoningDelta("Kevin ponders", speaker="kevin"))
        assert str(indicator.render()) == "Kevin is thinking..."

        await screen._on_event(ContentDelta("Hello.", speaker="kevin"))
        assert str(indicator.render()) == "Kevin is responding..."

        await screen._on_event(
            ToolActivity(
                name="create_entry",
                call_id="p1",
                arguments=json.dumps(
                    {
                        "kind": "character_note",
                        "title": "Debt",
                        "content": "Kevin owes the firm money.",
                    }
                ),
                result="Created character note 'Debt'.",
                speaker="kevin",
            )
        )
        assert str(indicator.render()) == "Kevin is noting down..."

        await screen._on_event(MemorySaved("A shared fact."))
        assert str(indicator.render()) == "Narrator is noting down..."

        screen._clear_activity()
        assert not indicator.display
        assert str(indicator.render()) == ""

# -- AI speaks first (v2.2.0 opening) ------------------------------------------------


async def test_scene_editor_opening_section_toggles_saves_and_duplicates(app):
    """The Opening section shows in both modes, hides its field while the
    toggle is off, persists with the template, and survives duplication.
    Bundled presets keep the controls read-only."""
    app.settings = Settings()
    async with app.run_test() as pilot:
        await pilot.click("#open-settings")
        assert await wait_until(lambda: isinstance(app.screen, SettingsScreen), pilot)
        await pilot.click("#scene-editor-btn")
        assert await wait_until(lambda: isinstance(app.screen, SceneEditorScreen), pilot)
        editor = app.screen

        # Bundled presets are read-only, including the new controls.
        assert editor.query_one("#opening-enabled", Switch).disabled
        assert editor.query_one("#opening-prompt", TextArea).read_only
        assert not editor.query_one("#opening-prompt", TextArea).display

        await pilot.click("#template-new-btn")
        await pilot.pause()
        switch = editor.query_one("#opening-enabled", Switch)
        prompt_area = editor.query_one("#opening-prompt", TextArea)
        assert not switch.disabled
        assert switch.value is False
        # The field hides while the toggle is off - in 1:1 mode...
        assert not prompt_area.display
        # ...and the section is available in Scene mode too.
        editor.query_one("#scene-mode-select", Select).value = MODE_SCENE
        await pilot.pause()
        assert editor.query_one("#persona-section").display
        assert not prompt_area.display
        # Toggling the switch on reveals the field.
        switch.value = True
        await pilot.pause()
        assert prompt_area.display

        editor.query_one("#template-name", Input).value = "Rainy Welcome"
        prompt_area.load_text("  The rain begins.  ")
        await pilot.click("#scene-save-btn")
        await pilot.pause()
        saved = template_by_name("Rainy Welcome")
        assert saved is not None and not saved.builtin
        assert saved.ai_opens is True
        assert saved.opening_prompt == "The rain begins."
        # Reloading the saved template restores both controls.
        editor.query_one("#template-select", Select).value = "Rainy Welcome"
        await pilot.pause()
        assert editor.query_one("#opening-enabled", Switch).value is True
        assert "The rain begins." in editor.query_one(
            "#opening-prompt", TextArea
        ).text
        assert editor.query_one("#opening-prompt", TextArea).display
        # Toggling off hides the field again; on reveals it.
        editor.query_one("#opening-enabled", Switch).value = False
        await pilot.pause()
        assert not editor.query_one("#opening-prompt", TextArea).display
        editor.query_one("#opening-enabled", Switch).value = True
        await pilot.pause()
        assert editor.query_one("#opening-prompt", TextArea).display

        # Duplicating carries the opening fields into the copy.
        await pilot.click("#template-duplicate-btn")
        await pilot.pause()
        assert editor.query_one("#template-name", Input).value == "Rainy Welcome copy"
        assert editor.query_one("#opening-enabled", Switch).value is True
        assert "The rain begins." in editor.query_one(
            "#opening-prompt", TextArea
        ).text


async def test_setup_starts_chat_with_verbatim_opening(app, monkeypatch):
    """Toggle on + non-empty field: the text is the first AI message
    verbatim, with no LLM call."""
    import kudos.ui.screens.setup_screen as setup_module

    save_template(
        ChatTemplate(
            name="Greeter",
            mode=MODE_CHAT,
            prompt="You are Kudos, a warm companion.",
            ai_opens=True,
            opening_prompt="Good evening! I saved you a seat by the window.",
        )
    )
    client = FakeClient()
    monkeypatch.setattr(
        setup_module, "OpenAICompatibleClient", lambda *args, **kwargs: client
    )
    app.settings = Settings(default_template="Greeter")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "Opening: predefined text" in preview
        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        # The opening is the first message, verbatim, from the assistant.
        assert len(screen.session.messages) == 1
        assert screen.session.messages[0].role == "assistant"
        assert screen.session.messages[0].content == (
            "Good evening! I saved you a seat by the window."
        )
        # No LLM call was made for the opener.
        assert client.calls == []
        # It renders as the assistant's message box and the chat is idle.
        layout = transcript_layout(screen)
        assert any("Good evening!" in entry for entry in layout)
        assert not screen._generating


async def test_setup_starts_scene_chat_with_generated_opening(app, monkeypatch):
    """Toggle on + empty field: the Narrator generates the opening itself."""
    import kudos.ui.screens.setup_screen as setup_module

    save_template(
        ChatTemplate(
            name="Open Stage",
            mode=MODE_SCENE,
            prompt="A rooftop party in the rain.",
            ai_opens=True,
        )
    )
    client = FakeClient()
    client.queue_stream([ContentDelta("The rain begins to fall over the party.")])
    monkeypatch.setattr(
        setup_module, "OpenAICompatibleClient", lambda *args, **kwargs: client
    )
    app.settings = Settings(default_template="Open Stage")
    async with app.run_test() as pilot:
        await pilot.click("#new-chat")
        assert isinstance(app.screen, SetupScreen)
        preview = str(app.screen.query_one("#template-preview", Static).render())
        assert "Opening: AI-generated" in preview
        app.screen.query_one("#endpoint", Input).value = "http://localhost:9999/v1"
        app.screen.query_one("#model", Input).value = "test-model"
        await pilot.click("#start-btn")
        assert await wait_until(lambda: isinstance(app.screen, ChatScreen), pilot)
        screen = app.screen
        assert isinstance(screen.engine, SceneEngine)
        done = await wait_until(
            lambda: not screen._generating
            and screen.session.messages
            and screen.session.messages[-1].role == "assistant",
            pilot,
        )
        assert done, "generated opening did not finish"
        # The AI spoke first: no user message anywhere.
        assert [m.role for m in screen.session.messages] == ["assistant"]
        assert screen.session.messages[0].content == (
            "The rain begins to fall over the party."
        )
        # The opening instruction guided the model (ephemerally)...
        system = client.calls[0]["messages"][0]["content"]
        assert "scene has just begun" in system
        # ...the scene itself comes from the template.
        assert screen.session.scene_prompt == "A rooftop party in the rain."
        # The narration renders as the Narrator's box.
        layout = transcript_layout(screen)
        assert any("The rain begins" in entry for entry in layout)


async def test_chat_opens_itself_when_auto_open(app):
    """auto_open runs the opening turn on mount for a brand-new 1:1 chat."""
    session = ChatSession(title="Opening chat", system_prompt="You are Kudos.")
    client = FakeClient()
    client.queue_stream([ContentDelta("Good evening! What shall we do?")])
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine, auto_open=True))
        done = await wait_until(
            lambda: not app.screen._generating and len(session.messages) == 1, pilot
        )
        assert done, "opening turn did not finish"
        assert session.messages[0].role == "assistant"
        assert session.messages[0].content == "Good evening! What shall we do?"
        assert "has just begun" in client.calls[0]["messages"][0]["content"]
        # Rendered as the Assistant's box; no user message on screen.
        titles = [
            str(widget.render())
            for widget in app.screen.query(".assistant-box .speaker-title")
        ]
        assert titles == ["Assistant"]
        layout = transcript_layout(app.screen)
        assert any("Good evening!" in entry for entry in layout)
        assert not app.screen.query(".user-msg")


async def test_opening_never_reruns_when_session_already_has_messages(app):
    """Resumed/forked chats never re-trigger the opening: the mount trigger
    only fires for an empty session."""
    session = ChatSession(title="Resumed", system_prompt="You are Kudos.")
    session.messages = [Message("user", "Hi"), Message("assistant", "Hello.")]
    client = FakeClient()
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine, auto_open=True))
        await pilot.pause()
        assert not app.screen._generating
        assert client.calls == []
        assert len(session.messages) == 2


async def test_opening_interrupted_in_chat_rolls_back_to_empty(app):
    """Stop during a generated 1:1 opening: the engine rolls the session
    back to empty, the partial block is dropped, and the user takes the
    floor."""
    session = ChatSession(title="Opening interrupted", system_prompt="You are Kudos.")
    client = FakeClient()
    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_stream(messages, *, tools=None):
        client.calls.append(
            {"kind": "stream", "messages": list(messages), "tools": tools}
        )
        started.set()
        yield ContentDelta("partial ")
        await release.wait()  # never set before we interrupt

    client.stream = slow_stream  # type: ignore[method-assign]
    engine = ChatEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine, auto_open=True))
        await asyncio.wait_for(started.wait(), timeout=5)
        await pilot.pause()
        assert app.screen._generating
        # The Stop button is live during the opening.
        assert not app.screen.query_one("#stop-btn").disabled

        await pilot.press("ctrl+s")  # stop the opening
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done

        # The engine rolled the session back to empty: nothing persisted.
        assert session.messages == []
        # The UI reports the interruption; the partial block is gone.
        system_texts = [
            str(getattr(w, "_markdown", ""))
            for w in app.screen.query("#chat-container Markdown")
        ]
        assert any("interrupted" in t.lower() for t in system_texts)
        assert not app.screen.query(".assistant-box")


async def test_scene_opening_stop_keeps_partial_and_records_fact(app):
    """Stop during a generated Scene opening is the graceful in-world stop:
    partial output kept, interruption fact recorded, and butt-ins stay
    available (Send shows Queue) while the opening runs."""
    session = make_scene_session()
    client = GatedClient()
    client.queue_stream(
        [ContentDelta("The stage is set."), ContentDelta(" and waits.")]
    )
    engine = SceneEngine(client, session)

    async with app.run_test() as pilot:
        app.push_screen(ChatScreen(session, engine, auto_open=True))
        assert await wait_until(lambda: client.started.is_set(), pilot)
        await pilot.pause()
        assert app.screen._generating
        assert not app.screen.query_one("#stop-btn").disabled
        # Butt-in stays available during the opening, like any Scene turn.
        send_button = app.screen.query_one("#send-btn", Button)
        assert not send_button.disabled
        assert str(send_button.label) == "Queue"

        await pilot.press("ctrl+s")
        # The engine is blocked mid-stream; the stop takes effect at the
        # next event boundary, so release the gate to let it continue.
        client.gate.set()
        done = await wait_until(lambda: not app.screen._generating, pilot)
        assert done, "scene opening did not finish after Stop"

        # Graceful: no rollback, partial output kept, fact recorded.
        assert [m.role for m in session.messages] == ["assistant"]
        assert session.messages[0].content == "The stage is set."
        assert session.interruption_facts == [INTERRUPTION_FACT]
