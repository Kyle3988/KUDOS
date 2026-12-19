"""Chat setup: endpoint, model, prompt selection, and an editable prompt."""

from __future__ import annotations

from textual import work
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Footer, Header, Input, Label, Select, Static, TextArea

from kudos.config import CUSTOM_PROMPT, DEFAULT_PROMPT
from kudos.core.engine import create_engine
from kudos.core.presets import Preset, list_presets, load_preset
from kudos.core.prompts import SavedPrompt, list_prompts, load_prompt, save_prompt
from kudos.core.session import MODE_SCENE, ChatSession
from kudos.llm.client import LLMError, OpenAICompatibleClient
from kudos.ui.screens.chat_screen import ChatScreen

CUSTOM_PRESET = "Custom"


class SavePromptDialog(ModalScreen[str | None]):
    """Ask for a name, then save the current prompt text to the library."""

    CSS = """
    SavePromptDialog {
        align: center middle;
    }
    #save-prompt-dialog {
        width: 60;
        height: auto;
        border: round $border;
        padding: 1 2;
        background: $surface;
    }
    #save-prompt-dialog Label {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-bottom: 1;
    }
    #prompt-name {
        width: 100%;
    }
    #save-prompt-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #save-prompt-buttons Button {
        width: 14;
        margin: 0 1;
    }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel", priority=True)]

    def __init__(self, prompt_text: str) -> None:
        super().__init__()
        self.prompt_text = prompt_text

    def compose(self):
        with Vertical(id="save-prompt-dialog"):
            yield Label("Save the current system prompt as:")
            yield Input(placeholder="Prompt name", id="prompt-name")
            with Horizontal(id="save-prompt-buttons"):
                yield Button("Save", variant="primary", id="save-prompt-save")
                yield Button("Cancel", id="save-prompt-cancel")

    def on_mount(self) -> None:
        self.query_one("#prompt-name", Input).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save-prompt-save":
            name = self.query_one("#prompt-name", Input).value
            try:
                saved = save_prompt(name, self.prompt_text)
            except ValueError as error:
                self.app.notify(str(error), severity="error")
                return
            except OSError:
                self.app.notify("Could not save the prompt.", severity="error")
                return
            self.dismiss(saved.name)
        elif event.button.id == "save-prompt-cancel":
            self.dismiss(None)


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
    #scene-summary {
        width: 100%;
        height: auto;
        margin-top: 1;
        padding: 1;
        color: $text-muted;
        border: round $border;
    }
    #prompt-section {
        width: 100%;
        height: auto;
    }
    #setup-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #setup-buttons Button {
        margin: 0 1;
    }
    #test-btn {
        width: 18;
    }
    #start-btn {
        width: 12;
    }
    #save-prompt-btn {
        width: 17;
    }
    #back-btn {
        width: 8;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self.presets: list[Preset] = list_presets()
        self.saved_prompts: list[SavedPrompt] = list_prompts()
        # Set while on_mount programmatically selects the default prompt; the
        # resulting Select.Changed message must not reload (and wipe) the text.
        self._initial_prompt_load = False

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
                yield Static(id="scene-summary")
                with Vertical(id="prompt-section"):
                    yield Label("Preset")
                    yield Select(
                        self._prompt_options(), id="preset-select", prompt="Choose a prompt"
                    )
                    yield Label("System prompt (editable; edits are not saved back to presets)")
                    yield TextArea(id="prompt-area")
            with Horizontal(id="setup-buttons"):
                yield Button("Test connection", id="test-btn")
                yield Button("Start chat", variant="primary", id="start-btn")
                yield Button("Save as preset…", id="save-prompt-btn")
                yield Button("Back", id="back-btn")
        yield Footer()

    def _prompt_options(self) -> list[tuple[str, str]]:
        """Bundled presets first, then saved prompts, then Custom."""
        options = [(preset.name, preset.name) for preset in self.presets]
        bundled = {preset.name for preset in self.presets}
        options += [
            (prompt.name, prompt.name)
            for prompt in self.saved_prompts
            if prompt.name not in bundled
        ]
        options.append((CUSTOM_PRESET, CUSTOM_PRESET))
        return options

    def on_mount(self) -> None:
        value, text = self._resolve_default_prompt()
        # The Settings scene editor's system prompt seeds new chats in both
        # modes when set; otherwise the configured default preset is used.
        saved_prompt = self.app.settings.scene_prompt.strip()
        if saved_prompt:
            value, text = CUSTOM_PRESET, saved_prompt
        if value is not None:
            self._initial_prompt_load = True
            self.query_one("#preset-select", Select).value = value
            self.query_one("#prompt-area", TextArea).load_text(text)
        self._sync_mode_ui()
        self.query_one("#endpoint", Input).focus()

    def _sync_mode_ui(self) -> None:
        """Saved mode decides whether this new chat is 1:1 or a Scene."""
        settings = self.app.settings
        scene = settings.mode == MODE_SCENE
        self.query_one("#prompt-section").display = not scene
        summary = self.query_one("#scene-summary", Static)
        summary.display = scene
        if scene:
            cast = ", ".join(p.name for p in settings.scene_personas) or "(none yet)"
            summary.update(
                "Scene mode - cast: "
                f"{cast}. Edit the scene template in Settings > Scene editor."
            )

    def _resolve_default_prompt(self) -> tuple[str | None, str]:
        """Default selection: the configured prompt when it still exists,
        else the Kudos default preset, else Custom."""
        settings = self.app.settings
        legal = {value for _, value in self._prompt_options()}
        name = settings.default_prompt
        if name == CUSTOM_PROMPT or name == CUSTOM_PRESET:
            return CUSTOM_PRESET, settings.default_prompt_text
        if name in legal:
            return name, self._prompt_content(name)
        if DEFAULT_PROMPT in legal:
            return DEFAULT_PROMPT, self._prompt_content(DEFAULT_PROMPT)
        if CUSTOM_PRESET in legal:
            return CUSTOM_PRESET, ""
        return None, ""

    def _prompt_content(self, name: str) -> str:
        """Text of a bundled preset or saved prompt; empty when neither exists."""
        try:
            return load_preset(name).content
        except (OSError, ValueError):
            pass
        try:
            return load_prompt(name).content
        except (OSError, ValueError):
            return ""

    def _load_prompt_into_prompt(self, name: str) -> None:
        prompt_area = self.query_one("#prompt-area", TextArea)
        content = "" if name == CUSTOM_PRESET else self._prompt_content(name)
        prompt_area.load_text(content)

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value is Select.NULL:
            return
        if event.select.id != "preset-select":
            return
        if self._initial_prompt_load:
            # The Changed message from on_mount's programmatic selection;
            # on_mount already loaded the matching text into the TextArea.
            self._initial_prompt_load = False
            return
        self._load_prompt_into_prompt(str(event.value))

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
        elif button_id == "save-prompt-btn":
            text = self.query_one("#prompt-area", TextArea).text
            self.app.push_screen(SavePromptDialog(text), callback=self._on_prompt_saved)
        elif button_id == "back-btn":
            self.app.pop_screen()

    def _on_prompt_saved(self, name: str | None) -> None:
        """Refresh the dropdown after the save dialog closed with a name."""
        if not name:
            return
        self.saved_prompts = list_prompts()
        options = self._prompt_options()
        values = {value for _, value in options}
        select = self.query_one("#preset-select", Select)
        select.set_options(options)
        bundled = {preset.name for preset in self.presets}
        if name not in bundled and name in values:
            # Selecting the new prompt reloads its (just-saved) text; skip when
            # a bundled preset shadows the name so user edits are not clobbered.
            select.value = name
        self.notify(f"Saved prompt \"{name}\" to prompts/.", severity="information")

    def _start_chat(self) -> None:
        endpoint = self.query_one("#endpoint", Input).value.strip()
        model = self.query_one("#model", Input).value.strip()
        api_key = self.query_one("#api-key", Input).value
        settings = self.app.settings

        if not endpoint:
            self.app.notify("Endpoint is required.", severity="error")
            return
        if not model:
            self.app.notify("Model is required.", severity="error")
            return

        if settings.mode == MODE_SCENE:
            # Build a fresh scene from the saved template: the scene prompt may
            # stay empty (the Narrator falls back to the default direction) and
            # the cast may start empty too. Each chat gets fresh personas.
            session = ChatSession(
                title="New scene",
                system_prompt="",
                mode=MODE_SCENE,
                scene_prompt=settings.scene_prompt,
            )
            for persona in settings.scene_personas:
                session.add_persona(persona.name, persona.description)
            session.preset_name = CUSTOM_PRESET
        else:
            prompt = self.query_one("#prompt-area", TextArea).text.strip()
            preset_name = self.query_one("#preset-select", Select).value
            if not prompt:
                self.app.notify("System prompt is empty.", severity="error")
                return
            if not isinstance(preset_name, str):
                preset_name = CUSTOM_PRESET
            session = ChatSession(title="New chat", system_prompt=prompt, preset_name=preset_name)
        client = OpenAICompatibleClient(endpoint, model, api_key)
        engine = create_engine(client, session, self.app.settings)
        # switch_screen replaces SetupScreen with ChatScreen in one transition.
        # (push_screen + pop_screen in the same frame would pop the ChatScreen
        # we just pushed, mounting and unmounting it before its Header settles.)
        self.app.switch_screen(ChatScreen(session, engine))