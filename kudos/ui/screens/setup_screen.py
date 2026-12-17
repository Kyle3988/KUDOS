"""Chat setup: endpoint, model, preset, and an editable system prompt."""

from __future__ import annotations

from textual import work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Select, TextArea

from kudos.core.engine import ChatEngine
from kudos.core.presets import Preset, list_presets, load_preset
from kudos.core.session import ChatSession
from kudos.llm.client import LLMError, OpenAICompatibleClient
from kudos.ui.screens.chat_screen import ChatScreen

CUSTOM_PRESET = "Custom"


class SetupScreen(Screen):
    """Configure a new chat before starting it."""

    CSS = """
    #setup-wrap {
        width: 100%;
        height: 1fr;
        padding: 1 6;
    }
    #setup-form {
        width: 100%;
        height: 1fr;
    }
    #setup-form Label {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-top: 1;
    }
    #setup-form Input {
        width: 100%;
    }
    #preset-select {
        width: 100%;
    }
    #prompt-area {
        width: 100%;
        height: 10;
        border: round $border;
    }
    #setup-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #setup-buttons Button {
        width: 18;
        margin: 0 1;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self.presets: list[Preset] = list_presets()

    def compose(self):
        yield Header(show_clock=True)
        with Vertical(id="setup-wrap"):
            with VerticalScroll(id="setup-form"):
                yield Label("Endpoint (OpenAI-compatible)")
                yield Input(
                    value=self.app.settings.endpoint,
                    placeholder="http://localhost:11434/v1",
                    id="endpoint",
                )
                yield Label("API key (optional)")
                yield Input(
                    value=self.app.settings.api_key,
                    placeholder="leave empty for local servers",
                    password=True,
                    id="api-key",
                )
                yield Label("Model")
                yield Input(value=self.app.settings.model, placeholder="qwen3:8b", id="model")
                yield Label("Preset")
                yield Select(self._preset_options(), id="preset-select", prompt="Choose a preset")
                yield Label("System prompt (editable; edits are not saved back to presets)")
                yield TextArea(id="prompt-area")
            with Horizontal(id="setup-buttons"):
                yield Button("Test connection", id="test-btn")
                yield Button("Start chat", variant="primary", id="start-btn")
                yield Button("Back", id="back-btn")
        yield Footer()

    def _preset_options(self) -> list[tuple[str, str]]:
        options = [(preset.name, preset.name) for preset in self.presets]
        options.append((CUSTOM_PRESET, CUSTOM_PRESET))
        return options

    def on_mount(self) -> None:
        prompt_area = self.query_one("#prompt-area", TextArea)
        default_preset = self.app.settings.system_prompt and CUSTOM_PRESET
        if not default_preset and self.presets:
            default_preset = self.presets[0].name
        if default_preset:
            self.query_one("#preset-select", Select).value = default_preset
            if default_preset == CUSTOM_PRESET:
                prompt_area.load_text(self.app.settings.system_prompt)
            else:
                self._load_preset_into_prompt(default_preset)
        self.query_one("#endpoint", Input).focus()

    def _load_preset_into_prompt(self, name: str) -> None:
        prompt_area = self.query_one("#prompt-area", TextArea)
        if name == CUSTOM_PRESET:
            prompt_area.load_text("")
            return
        try:
            preset = load_preset(name)
        except (OSError, ValueError):
            return
        prompt_area.load_text(preset.content)

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id != "preset-select" or event.value is Select.NULL:
            return
        self._load_preset_into_prompt(str(event.value))

    @work
    async def test_connection(self) -> None:
        endpoint = self.query_one("#endpoint", Input).value.strip()
        model = self.query_one("#model", Input).value.strip()
        api_key = self.query_one("#api-key", Input).value
        client = OpenAICompatibleClient(endpoint or "http://localhost", model or "test", api_key)
        try:
            models = await client.list_models()
        except LLMError as error:
            self.app.notify(f"Connection failed: {error}", severity="error", timeout=8)
            return
        finally:
            await client.aclose()
        if models:
            self.app.notify(
                f"Connected. {len(models)} model(s) available.", severity="information", timeout=5
            )
        else:
            self.app.notify("Connected, but the server listed no models.", severity="warning")

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "test-btn":
            self.test_connection()
        elif button_id == "start-btn":
            self._start_chat()
        elif button_id == "back-btn":
            self.app.pop_screen()

    def _start_chat(self) -> None:
        endpoint = self.query_one("#endpoint", Input).value.strip()
        model = self.query_one("#model", Input).value.strip()
        api_key = self.query_one("#api-key", Input).value
        prompt = self.query_one("#prompt-area", TextArea).text.strip()
        preset_name = self.query_one("#preset-select", Select).value

        if not endpoint:
            self.app.notify("Endpoint is required.", severity="error")
            return
        if not model:
            self.app.notify("Model is required.", severity="error")
            return
        if not prompt:
            self.app.notify("System prompt is empty.", severity="error")
            return

        if not isinstance(preset_name, str):
            preset_name = CUSTOM_PRESET
        session = ChatSession(title="New chat", system_prompt=prompt, preset_name=preset_name)
        client = OpenAICompatibleClient(endpoint, model, api_key)
        engine = ChatEngine(client, session)
        # switch_screen replaces SetupScreen with ChatScreen in one transition.
        # (push_screen + pop_screen in the same frame would pop the ChatScreen
        # we just pushed, mounting and unmounting it before its Header settles.)
        self.app.switch_screen(ChatScreen(session, engine))