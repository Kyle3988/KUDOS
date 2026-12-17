"""Settings screen: endpoint, API key, model, and default system prompt."""

from __future__ import annotations

from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, TextArea

from kudos.config import Settings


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
                yield Label("Default system prompt for new chats (empty = use first preset)")
                yield TextArea(id="settings-prompt")
            with Horizontal(id="settings-buttons"):
                yield Button("Save", variant="success", id="save-btn")
                yield Button("Back", id="back-btn")
        yield Footer()

    def on_mount(self) -> None:
        settings = self.app.settings
        self.query_one("#endpoint", Input).value = settings.endpoint
        self.query_one("#api-key", Input).value = settings.api_key
        self.query_one("#model", Input).value = settings.model
        if settings.system_prompt:
            self.query_one("#settings-prompt", TextArea).load_text(settings.system_prompt)
        self.query_one("#endpoint", Input).focus()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save-btn":
            settings = Settings(
                endpoint=self.query_one("#endpoint", Input).value.strip(),
                model=self.query_one("#model", Input).value.strip(),
                api_key=self.query_one("#api-key", Input).value,
                system_prompt=self.query_one("#settings-prompt", TextArea).text.strip(),
            )
            if not settings.endpoint or not settings.model:
                self.app.notify("Endpoint and model are required.", severity="error")
                return
            self.app.update_settings(settings)
            self.app.notify("Settings saved.", severity="information")
        elif event.button.id == "back-btn":
            self.app.pop_screen()