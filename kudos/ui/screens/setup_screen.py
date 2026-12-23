"""Chat setup: endpoint, model, and read-only template selection."""

from __future__ import annotations

from textual import work
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Button, Footer, Header, Input, Label, Select, Static

from kudos.config import DEFAULT_PROMPT
from kudos.core.engine import create_engine
from kudos.core.session import MODE_SCENE, ChatSession, Message
from kudos.core.templates import ChatTemplate, list_templates
from kudos.llm.client import LLMError, OpenAICompatibleClient
from kudos.ui.screens.chat_screen import ChatScreen


class SetupScreen(Screen):
    """Configure endpoint/model and pick a template before starting a chat."""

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
    #template-select {
        width: 100%;
    }
    #template-preview {
        width: 100%;
        height: auto;
        margin-top: 1;
        padding: 1;
        color: $text-muted;
        border: round $border;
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
    #back-btn {
        width: 8;
    }
    """

    BINDINGS = [Binding("escape", "go_back", "Back", priority=True)]

    def __init__(self) -> None:
        super().__init__()
        self.templates: list[ChatTemplate] = list_templates()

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
                yield Input(value=self.app.settings.model, placeholder="gemma4-64k", id="model")
                yield Label("Template")
                yield Select(
                    self._template_options(), id="template-select", prompt="Choose a template"
                )
                yield Static(id="template-preview")
            with Horizontal(id="setup-buttons"):
                yield Button("Test connection", id="test-btn")
                yield Button("Start chat", variant="primary", id="start-btn")
                yield Button("Back", id="back-btn")
        yield Footer()

    def _template_options(self) -> list[tuple[str, str]]:
        return [(template.name, template.name) for template in self.templates]

    def _template_for(self, name: str) -> ChatTemplate | None:
        for template in self.templates:
            if template.name == name:
                return template
        return None

    def _resolve_default_template(self) -> str | None:
        """Settings' default template when it exists, else Kudos default, else first."""
        legal = {template.name for template in self.templates}
        wanted = self.app.settings.default_template
        if wanted in legal:
            return wanted
        if DEFAULT_PROMPT in legal:
            return DEFAULT_PROMPT
        return self.templates[0].name if self.templates else None

    def on_mount(self) -> None:
        value = self._resolve_default_template()
        if value is not None:
            self.query_one("#template-select", Select).value = value
        self._sync_preview()
        self.query_one("#endpoint", Input).focus()

    def _sync_preview(self, name: str | None = None) -> None:
        if name is None:
            value = self.query_one("#template-select", Select).value
            name = value if isinstance(value, str) and value is not Select.NULL else None
        preview = self.query_one("#template-preview", Static)
        template = self._template_for(name) if name is not None else None
        if template is None:
            preview.update("Select a template to see its mode, prompt, and cast.")
            return
        mode_label = "Scene" if template.mode == MODE_SCENE else "1:1 chat"
        lines = [
            f"Mode: {mode_label}",
            "",
            "System prompt:",
            template.prompt.strip() or "(uses the default Narrator prompt)",
        ]
        if template.mode == MODE_SCENE:
            lines.append("")
            if template.personas:
                lines.append("Personas:")
                for persona in template.personas:
                    line = f"- {persona.name}"
                    if persona.description:
                        line += f": {persona.description}"
                    lines.append(line)
            else:
                lines.append("Personas: (none yet - the Narrator can create them in the scene)")
        if template.ai_opens:
            lines.append("")
            lines.append(
                "Opening: predefined text (the first AI message)"
                if template.opening_prompt.strip()
                else "Opening: AI-generated"
            )
        preview.update("\n".join(lines))

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id != "template-select" or event.value is Select.NULL:
            return
        self._sync_preview(str(event.value))

    def action_go_back(self) -> None:
        self.app.pop_screen()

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
        settings = self.app.settings

        if not endpoint:
            self.app.notify("Endpoint is required.", severity="error")
            return
        if not model:
            self.app.notify("Model is required.", severity="error")
            return
        selected = self.query_one("#template-select", Select).value
        template = (
            self._template_for(selected)
            if isinstance(selected, str) and selected is not Select.NULL
            else None
        )
        if template is None:
            self.app.notify("Choose a template.", severity="error")
            return

        if template.mode == MODE_SCENE:
            # Build a fresh scene from the template: the scene prompt may stay
            # empty (the Narrator falls back to its default direction) and the
            # cast may start empty too. Each chat gets fresh personas.
            session = ChatSession(
                title="New scene",
                system_prompt="",
                mode=MODE_SCENE,
                scene_prompt=template.prompt.strip(),
            )
            for persona in template.personas:
                session.add_persona(persona.name, persona.description)
            session.preset_name = template.name
        else:
            prompt = template.prompt.strip()
            if not prompt:
                self.app.notify("Template system prompt is empty.", severity="error")
                return
            session = ChatSession(
                title="New chat", system_prompt=prompt, preset_name=template.name
            )
        # "AI speaks first": a non-empty opening is the first AI message
        # verbatim (no LLM call); an empty one lets the AI generate its own
        # opening turn when the chat screen mounts.
        auto_open = False
        if template.ai_opens:
            opening = template.opening_prompt.strip()
            if opening:
                session.messages.append(Message("assistant", opening))
            else:
                auto_open = True
        client = OpenAICompatibleClient(endpoint, model, api_key)
        engine = create_engine(client, session, self.app.settings)
        # switch_screen replaces SetupScreen with ChatScreen in one transition.
        # (push_screen + pop_screen in the same frame would pop the ChatScreen
        # we just pushed, mounting and unmounting it before its Header settles.)
        self.app.switch_screen(ChatScreen(session, engine, auto_open=auto_open))
