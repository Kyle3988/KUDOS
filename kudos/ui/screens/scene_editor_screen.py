"""Scene editor page: system prompt, 1:1/Scene mode toggle, and personas.

Reachable from :class:`~kudos.ui.screens.settings_screen.SettingsScreen`. The
edited configuration is the default template for new chats and is persisted
in ``settings.json`` when Save is pressed, in either 1:1 or Scene mode.
"""

from __future__ import annotations

from dataclasses import replace

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Select, Static, TextArea

from kudos.config import ScenePersona
from kudos.core.session import MODE_CHAT, MODE_SCENE


class SceneEditorScreen(Screen):
    """Edit the saved scene template: prompt, mode, and persona cast."""

    CSS = """
    #scene-editor-wrap {
        width: 100%;
        height: 1fr;
        padding: 0 6;
    }
    #scene-editor-form {
        width: 100%;
        height: 1fr;
    }
    #scene-editor-form Label {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-top: 0;
    }
    #scene-editor-prompt {
        width: 100%;
        height: 6;
        border: round $border;
    }
    #scene-mode-select {
        width: 100%;
    }
    #persona-section {
        width: 100%;
        height: auto;
    }
    #persona-list {
        width: 100%;
        height: auto;
        max-height: 4;
        color: $text;
    }
    #persona-add {
        width: 100%;
        height: 3;
    }
    #persona-add Input {
        width: 1fr;
        margin-right: 1;
    }
    #persona-add Button {
        width: 10;
    }
    #scene-editor-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #scene-editor-buttons Button {
        width: 14;
        margin: 0 1;
    }
    """

    BINDINGS = [Binding("escape", "go_back", "Back", priority=True)]

    def __init__(self) -> None:
        super().__init__()
        self._personas: list[ScenePersona] = []

    def compose(self):
        settings = self.app.settings
        yield Header(show_clock=True)
        with Vertical(id="scene-editor-wrap"):
            with VerticalScroll(id="scene-editor-form"):
                yield Label("System prompt for new chats (empty uses the default)")
                yield TextArea(id="scene-editor-prompt")
                yield Label("Conversation mode for new chats")
                yield Select(
                    [("1:1 chat", MODE_CHAT), ("Scene", MODE_SCENE)],
                    value=(
                        settings.mode
                        if settings.mode in (MODE_CHAT, MODE_SCENE)
                        else MODE_CHAT
                    ),
                    id="scene-mode-select",
                )
                with Vertical(id="persona-section"):
                    yield Label("Personas (Scene mode)")
                    yield Static(id="persona-list")
                    with Horizontal(id="persona-add"):
                        yield Input(placeholder="Persona name", id="persona-name")
                        yield Input(
                            placeholder="One-sentence description",
                            id="persona-description",
                        )
                        yield Button("Add", id="persona-add-btn")
            with Horizontal(id="scene-editor-buttons"):
                yield Button("Save", variant="primary", id="scene-save-btn")
                yield Button("Back", id="scene-back-btn")
        yield Footer()

    def on_mount(self) -> None:
        self._personas = [
            ScenePersona(persona.name, persona.description)
            for persona in self.app.settings.scene_personas
        ]
        self.query_one("#scene-editor-prompt", TextArea).load_text(
            self.app.settings.scene_prompt
        )
        self._refresh_cast()
        self._sync_mode_ui()
        self.query_one("#scene-editor-prompt", TextArea).focus()

    def _mode(self) -> str:
        value = self.query_one("#scene-mode-select", Select).value
        return str(value) if isinstance(value, str) else MODE_CHAT

    def _sync_mode_ui(self) -> None:
        """Personas are only relevant in Scene mode."""
        self.query_one("#persona-section").display = self._mode() == MODE_SCENE

    def _refresh_cast(self) -> None:
        if not self._personas:
            text = "(no personas yet - add some below, or let the Narrator create more in the scene)"
        else:
            lines = []
            for persona in self._personas:
                line = f"- {persona.name}"
                if persona.description:
                    line += f": {persona.description}"
                lines.append(line)
            text = "\n".join(lines)
        self.query_one("#persona-list", Static).update(text)

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "scene-mode-select" and event.value is not Select.NULL:
            self._sync_mode_ui()

    def action_go_back(self) -> None:
        self.app.pop_screen()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "persona-add-btn":
            name = self.query_one("#persona-name", Input).value.strip()
            if not name:
                self.app.notify("Persona name is required.", severity="error")
                return
            description = self.query_one("#persona-description", Input).value.strip()
            self._personas.append(ScenePersona(name=name, description=description))
            self.query_one("#persona-name", Input).clear()
            self.query_one("#persona-description", Input).clear()
            self._refresh_cast()
        elif button_id == "scene-save-btn":
            self._save()
        elif button_id == "scene-back-btn":
            self.app.pop_screen()

    def _save(self) -> None:
        """Persist the editor values in either mode (personas are kept)."""
        updated = replace(
            self.app.settings,
            mode=self._mode(),
            scene_prompt=self.query_one("#scene-editor-prompt", TextArea).text,
            scene_personas=[
                ScenePersona(persona.name, persona.description)
                for persona in self._personas
            ],
        )
        try:
            self.app.update_settings(updated)
        except OSError as error:
            self.app.notify(f"Could not save scene settings: {error}", severity="error")
            return
        self.app.notify("Scene settings saved.", severity="information")
