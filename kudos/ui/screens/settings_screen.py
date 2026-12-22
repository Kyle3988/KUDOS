"""Settings screen: endpoint, API key, model, compaction, and default template."""

from __future__ import annotations

import math
from dataclasses import replace

from textual import work
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.css.query import NoMatches
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Select, Static, Switch

from kudos.config import (
    DEFAULT_AUTO_CONTINUE_DELAY,
    DEFAULT_COMPACTION_WINDOW,
    DEFAULT_MESSAGE_THRESHOLD,
    DEFAULT_PROMPT,
    format_auto_continue_delay,
    parse_auto_continue_delay,
    parse_compaction_window,
    parse_message_threshold,
)
from kudos.core.templates import ChatTemplate, list_templates
from kudos.llm.client import LLMError, OpenAICompatibleClient
from kudos.ui.screens.scene_editor_screen import SceneEditorScreen

CUSTOM_MODEL = "custom"
"""Sentinel Select value for entering a model id manually."""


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
    #default-template-select, #model-select {
        width: 100%;
    }
    #auto-continue-row {
        width: 100%;
        height: 3;
    }
    #auto-continue {
        width: auto;
        margin-right: 1;
    }
    #auto-continue-delay {
        width: 1fr;
    }
    #model-row {
        width: 100%;
        height: 3;
    }
    #model-row Select {
        width: 1fr;
    }
    #refresh-models-btn {
        width: 18;
        margin-left: 1;
    }
    #model-status {
        width: 100%;
        height: auto;
        min-height: 1;
        color: $text-muted;
        padding: 0 1;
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
        self._templates: list[ChatTemplate] = list_templates()
        self._models: list[str] = []
        self._initial_endpoint = ""
        self._initial_api_key = ""
        self._ignore_unchanged_inputs = False

    def compose(self):
        yield Header(show_clock=True)
        with Vertical(id="settings-wrap"):
            with VerticalScroll(id="settings-form"):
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
                saved_model = self.app.settings.model
                yield Label("Model")
                with Horizontal(id="model-row"):
                    yield Select(
                        [(saved_model, saved_model), ("Custom…", CUSTOM_MODEL)],
                        value=saved_model,
                        id="model-select",
                        prompt="Choose a model",
                    )
                    yield Button("Refresh models", id="refresh-models-btn")
                yield Static("", id="model-status")
                yield Input(placeholder="qwen3:8b", id="model")
                yield Label("Default template for new chats")
                yield Select(
                    self._template_options(),
                    id="default-template-select",
                    prompt="Choose a template",
                )
                yield Label("Message threshold for context compaction (0 = disabled)")
                yield Input(
                    value=str(self.app.settings.message_threshold),
                    placeholder=str(DEFAULT_MESSAGE_THRESHOLD),
                    id="message-threshold",
                )
                yield Label("Compaction window (oldest messages summarized per pass)")
                yield Input(
                    value=str(self.app.settings.compaction_window),
                    placeholder=str(DEFAULT_COMPACTION_WINDOW),
                    id="compaction-window",
                )
                yield Label("Auto-continue chat after inactivity (off by default)")
                with Horizontal(id="auto-continue-row"):
                    yield Switch(
                        value=self.app.settings.auto_continue,
                        id="auto-continue",
                    )
                    yield Input(
                        value=format_auto_continue_delay(
                            self.app.settings.auto_continue_delay
                        ),
                        placeholder=str(DEFAULT_AUTO_CONTINUE_DELAY),
                        id="auto-continue-delay",
                    )
            with Horizontal(id="settings-buttons"):
                yield Button("Scene editor…", id="scene-editor-btn")
                yield Button("Save", variant="success", id="save-btn")
                yield Button("Back", id="back-btn")
        yield Footer()

    def _template_options(self) -> list[tuple[str, str]]:
        return [(template.name, template.name) for template in self._templates]

    def _resolve_default_template(self) -> str | None:
        legal = {template.name for template in self._templates}
        wanted = self.app.settings.default_template
        if wanted in legal:
            return wanted
        if DEFAULT_PROMPT in legal:
            return DEFAULT_PROMPT
        return self._templates[0].name if self._templates else None

    def _refresh_template_options(self) -> None:
        select = self.query_one("#default-template-select", Select)
        current = select.value if isinstance(select.value, str) else None
        self._templates = list_templates()
        legal = {template.name for template in self._templates}
        select.set_options(self._template_options())
        target = current if current in legal else self._resolve_default_template()
        if target in legal:
            select.value = target

    def on_mount(self) -> None:
        select = self.query_one("#default-template-select", Select)
        target = self._resolve_default_template()
        if target is not None:
            select.value = target
        self.query_one("#message-threshold", Input).value = str(
            self.app.settings.message_threshold
        )
        self.query_one("#compaction-window", Input).value = str(
            self.app.settings.compaction_window
        )
        self.query_one("#auto-continue", Switch).value = self.app.settings.auto_continue
        self.query_one("#auto-continue-delay", Input).value = (
            format_auto_continue_delay(self.app.settings.auto_continue_delay)
        )
        self.query_one("#endpoint", Input).focus()
        self._initial_endpoint = self.query_one("#endpoint", Input).value.strip()
        self._initial_api_key = self.query_one("#api-key", Input).value.strip()
        self._ignore_unchanged_inputs = True
        self.refresh_models()

    def on_screen_resume(self) -> None:
        try:
            self._refresh_template_options()
        except NoMatches:
            pass

    def _show_custom_model(self, visible: bool) -> None:
        self.query_one("#model", Input).display = visible

    def _chosen_model(self) -> str:
        """The model to save: the editable field is canonical (seeded by Select)."""
        value = self.query_one("#model", Input).value.strip()
        if value:
            return value
        selected = self.query_one("#model-select", Select).value
        return str(selected) if isinstance(selected, str) and selected != CUSTOM_MODEL else ""

    def _set_model_status(self, text: str) -> None:
        self.query_one("#model-status", Static).update(text)

    @work(exclusive=True, group="model-list")
    async def refresh_models(self) -> None:
        """Fetch available model ids asynchronously from the current endpoint."""
        endpoint = self.query_one("#endpoint", Input).value.strip()
        api_key = self.query_one("#api-key", Input).value.strip()
        current = self._chosen_model() or self.app.settings.model
        if not endpoint:
            self._set_model_status("Enter an endpoint to load models.")
            self._apply_models([], current)
            return
        self._set_model_status("Loading models…")
        client: OpenAICompatibleClient | None = None
        try:
            client = OpenAICompatibleClient(endpoint, current or "model", api_key)
            models = await client.list_models()
        except LLMError as error:
            self._set_model_status(f"Could not load models: {error}")
            self.app.notify(f"Could not load models: {error}", severity="warning")
            self._apply_models([], current)
            return
        except Exception as error:  # defensive: never crash on bad server data
            self._set_model_status(f"Could not load models: {error}")
            self.app.notify(f"Could not load models: {error}", severity="warning")
            self._apply_models([], current)
            return
        finally:
            if client is not None:
                await client.aclose()
        cleaned: list[str] = []
        for model in models:
            name = str(model).strip()
            if name and name not in cleaned:
                cleaned.append(name)
        self._apply_models(cleaned, current)
        if cleaned:
            if current in cleaned:
                self._set_model_status(f"{len(cleaned)} model(s) available.")
            else:
                self._set_model_status(
                    f"{len(cleaned)} model(s) available; current model is not listed."
                )
        else:
            self._set_model_status(
                "The endpoint listed no models. Enter a model id manually."
            )
            self.app.notify(
                "The endpoint listed no models; enter a model id manually.",
                severity="warning",
            )

    def _apply_models(self, models: list[str], current: str) -> None:
        """Populate the dropdown, keeping the current model via Custom fallback."""
        self._models = list(models)
        select = self.query_one("#model-select", Select)
        options: list[tuple[str, str]] = [(model, model) for model in models]
        options.append(("Custom…", CUSTOM_MODEL))
        select.set_options(options)
        if current in models:
            select.value = current
            self.query_one("#model", Input).value = current
            self._show_custom_model(False)
        else:
            select.value = CUSTOM_MODEL
            if current:
                self.query_one("#model", Input).value = current
            self._show_custom_model(True)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id not in ("endpoint", "api-key"):
            return
        if self._ignore_unchanged_inputs:
            endpoint = self.query_one("#endpoint", Input).value.strip()
            api_key = self.query_one("#api-key", Input).value.strip()
            if endpoint == self._initial_endpoint and api_key == self._initial_api_key:
                return
            self._ignore_unchanged_inputs = False
        self.refresh_models()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "model-select" and event.value is not Select.NULL:
            value = str(event.value)
            if value == CUSTOM_MODEL:
                self._show_custom_model(True)
            else:
                self.query_one("#model", Input).value = value
                self._show_custom_model(False)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "save-btn":
            template_value = self.query_one("#default-template-select", Select).value
            if not isinstance(template_value, str):
                self.app.notify("Choose a default template.", severity="error")
                return
            raw_threshold = self.query_one("#message-threshold", Input).value.strip()
            raw_window = self.query_one("#compaction-window", Input).value.strip()
            threshold = parse_message_threshold(
                raw_threshold, self.app.settings.message_threshold
            )
            window = parse_compaction_window(
                raw_window, self.app.settings.compaction_window
            )
            if str(threshold) != raw_threshold or str(window) != raw_window:
                self.app.notify(
                    "Invalid compaction values were replaced with safe defaults.",
                    severity="warning",
                )
            raw_delay = self.query_one("#auto-continue-delay", Input).value.strip()
            delay = parse_auto_continue_delay(
                raw_delay, self.app.settings.auto_continue_delay
            )
            try:
                parsed_delay = float(raw_delay)
                valid_delay = math.isfinite(parsed_delay) and parsed_delay > 0
            except ValueError:
                valid_delay = False
            if not valid_delay:
                self.app.notify(
                    "Invalid auto-continue delay; using the previous value.",
                    severity="warning",
                )
            settings = replace(
                self.app.settings,
                endpoint=self.query_one("#endpoint", Input).value.strip(),
                model=self._chosen_model(),
                api_key=self.query_one("#api-key", Input).value,
                message_threshold=threshold,
                compaction_window=window,
                default_template=template_value,
                auto_continue=self.query_one("#auto-continue", Switch).value,
                auto_continue_delay=delay,
            )
            if not settings.endpoint or not settings.model:
                self.app.notify("Endpoint and model are required.", severity="error")
                return
            self.app.update_settings(settings)
            self.app.notify("Settings saved.", severity="information")
        elif event.button.id == "refresh-models-btn":
            self.refresh_models()
        elif event.button.id == "scene-editor-btn":
            self.app.push_screen(SceneEditorScreen())
        elif event.button.id == "back-btn":
            self.app.pop_screen()
