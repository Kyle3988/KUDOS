"""Settings screen: endpoint, API key, model, and default prompt selection."""

from __future__ import annotations

from dataclasses import replace

from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Select, TextArea

from kudos.config import CUSTOM_PROMPT, DEFAULT_PROMPT
from kudos.core.presets import list_presets
from kudos.core.prompts import list_prompts
from kudos.ui.screens.scene_editor_screen import SceneEditorScreen


class SettingsScreen(Screen):
    """Edit the persisted application settings."""

    CSS = """
    #settings-wrap {
        width: 100%;
        height: 1fr;
        padding: 1 6;
    }
    #settings-form {
        width: 100%;
        height: 1fr;
    }
    #settings-form Label {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-top: 1;
    }
    #settings-form Input {
        width: 100%;
    }
    #default-prompt-select {
        width: 100%;
    }
    #settings-prompt {
        width: 100%;
        height: 10;
        border: round $border;
    }
    #settings-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #settings-buttons Button {
        width: 18;
        margin: 0 1;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self.bundled = list_presets()
        self.saved = list_prompts()

    def compose(self):
        yield Header(show_clock=True)
        with Vertical(id="settings-wrap"):
            with VerticalScroll(id="settings-form"):
                yield Label("Endpoint (OpenAI-compatible)")
                yield Input(placeholder="http://localhost:11434/v1", id="endpoint")
                yield Label("API key (optional)")
                yield Input(
                    placeholder="leave empty for local servers", password=True, id="api-key"
                )
                yield Label("Model")
                yield Input(placeholder="qwen3:8b", id="model")
                yield Label("Default system prompt for new chats")
                yield Select(
                    self._prompt_options(), id="default-prompt-select", prompt="Choose a prompt"
                )
                yield TextArea(id="settings-prompt")
            with Horizontal(id="settings-buttons"):
                yield Button("Scene editor…", id="scene-editor-btn")
                yield Button("Save", variant="success", id="save-btn")
                yield Button("Back", id="back-btn")
        yield Footer()

    def _prompt_options(self) -> list[tuple[str, str]]:
        """Bundled presets, then saved prompts, then a Custom free-text option."""
        bundled_names = {preset.name for preset in self.bundled}
        options = [(preset.name, preset.name) for preset in self.bundled]
        options += [
            (prompt.name, prompt.name)
            for prompt in self.saved
            if prompt.name not in bundled_names
        ]
        options.append(("Custom (free text)", CUSTOM_PROMPT))
        return options

    def on_mount(self) -> None:
        settings = self.app.settings
        self.query_one("#endpoint", Input).value = settings.endpoint
        self.query_one("#api-key", Input).value = settings.api_key
        self.query_one("#model", Input).value = settings.model
        select = self.query_one("#default-prompt-select", Select)
        value = settings.default_prompt
        legal = {option_value for _, option_value in self._prompt_options()}
        if value not in legal:
            # The saved choice no longer exists (e.g. the prompt was deleted).
            value = DEFAULT_PROMPT if DEFAULT_PROMPT in legal else CUSTOM_PROMPT
        select.value = value
        self.query_one("#settings-prompt", TextArea).load_text(settings.default_prompt_text)
        self._sync_prompt_visibility(value)
        self.query_one("#endpoint", Input).focus()

    def _sync_prompt_visibility(self, value: str) -> None:
        """The free-text area is only relevant for the Custom option."""
        self.query_one("#settings-prompt", TextArea).display = value == CUSTOM_PROMPT

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "default-prompt-select" and event.value is not Select.NULL:
            self._sync_prompt_visibility(str(event.value))

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save-btn":
            prompt_value = self.query_one("#default-prompt-select", Select).value
            if not isinstance(prompt_value, str):
                self.app.notify("Choose a default prompt.", severity="error")
                return
            settings = replace(
                self.app.settings,
                endpoint=self.query_one("#endpoint", Input).value.strip(),
                model=self.query_one("#model", Input).value.strip(),
                api_key=self.query_one("#api-key", Input).value,
                default_prompt=prompt_value,
                default_prompt_text=(
                    self.query_one("#settings-prompt", TextArea).text.strip()
                    if prompt_value == CUSTOM_PROMPT
                    else ""
                ),
            )
            if not settings.endpoint or not settings.model:
                self.app.notify("Endpoint and model are required.", severity="error")
                return
            self.app.update_settings(settings)
            self.app.notify("Settings saved.", severity="information")
        elif event.button.id == "scene-editor-btn":
            self.app.push_screen(SceneEditorScreen())
        elif event.button.id == "back-btn":
            self.app.pop_screen()