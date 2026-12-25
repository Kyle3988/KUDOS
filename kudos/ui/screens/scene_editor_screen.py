"""Settings > Scene editor: the library of named new-chat templates.

Create, edit, duplicate, and delete templates. A template stores a name,
conversation mode (1:1 or Scene), the system/scene prompt, and (for Scene) the
starting persona cast. Bundled presets are listed read-only and can be
duplicated into editable templates.
"""

from __future__ import annotations

from dataclasses import replace

from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    Select,
    Static,
    Switch,
    TextArea,
)

from kudos.config import DEFAULT_PROMPT, ScenePersona
from kudos.core.session import MODE_CHAT, MODE_SCENE
from kudos.core.templates import (
    ChatTemplate,
    delete_template,
    list_templates,
    save_template,
    suggested_copy_name,
)


class SceneEditorScreen(Screen):
    """Manage the library of named chat templates."""

    CSS = """
    #scene-editor-wrap {
        width: 100%;
        height: 1fr;
        padding: 1 6;
    }
    #scene-editor-form {
        width: 100%;
        height: 1fr;
    }
    #scene-editor-form Label {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-top: 1;
    }
    #scene-editor-form Input, #scene-editor-form Select {
        width: 100%;
    }
    #template-row, #template-actions, #name-mode-row,
    #persona-add, #persona-remove-row {
        width: 100%;
        height: 3;
    }
    #template-row #template-select {
        width: 1fr;
    }
    #template-actions Button {
        margin-right: 1;
    }
    #template-status {
        width: 100%;
        height: auto;
        min-height: 1;
        color: $text-muted;
        padding: 0 1;
    }
    #name-mode-labels {
        width: 100%;
        height: 1;
    }
    #name-mode-labels Label {
        width: 1fr;
    }
    #name-mode-labels Label:last-child {
        width: 20;
        margin-left: 1;
    }
    #name-mode-row Input {
        width: 1fr;
    }
    #name-mode-row #scene-mode-select {
        width: 20;
        margin-left: 1;
    }
    #scene-editor-prompt {
        width: 100%;
        height: 1fr;
        min-height: 5;
        border: round $border;
    }
    #persona-section {
        width: 100%;
        height: auto;
    }
    #persona-list {
        width: 100%;
        height: auto;
        max-height: 6;
        color: $text;
    }
    #persona-add Input, #persona-remove-row Select {
        width: 1fr;
        margin-right: 1;
    }
    #opening-section {
        width: 100%;
        height: auto;
    }
    #opening-row {
        width: 100%;
        height: 3;
    }
    #opening-enabled {
        width: auto;
        margin-right: 1;
    }
    #opening-prompt {
        width: 100%;
        height: auto;
        min-height: 3;
        max-height: 8;
        border: round $border;
    }
    #scene-editor-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #scene-editor-buttons Button {
        margin: 0 1;
    }
    """

    BINDINGS = [Binding("escape", "go_back", "Back", priority=True)]

    def __init__(self) -> None:
        super().__init__()
        self._templates: list[ChatTemplate] = list_templates()
        self._personas: list[ScenePersona] = []
        self._editing_name: str | None = None
        self._is_builtin = False
        self._editable = True

    def compose(self):
        yield Header(show_clock=True)
        with Vertical(id="scene-editor-wrap"):
            with VerticalScroll(id="scene-editor-form"):
                yield Label("Template")
                with Horizontal(id="template-row"):
                    yield Select(
                        self._template_options(),
                        id="template-select",
                        prompt="Choose a template",
                    )
                with Horizontal(id="template-actions"):
                    yield Button("New", id="template-new-btn")
                    yield Button("Duplicate", id="template-duplicate-btn")
                    yield Button("Delete", id="template-delete-btn")
                yield Static("", id="template-status")
                with Horizontal(id="name-mode-labels"):
                    yield Label("Name")
                    yield Label("Mode for new chats")
                with Horizontal(id="name-mode-row"):
                    yield Input(placeholder="Template name", id="template-name")
                    yield Select(
                        [("1:1 chat", MODE_CHAT), ("Scene", MODE_SCENE)],
                        value=MODE_CHAT,
                        id="scene-mode-select",
                    )
                yield Label("System prompt")
                yield TextArea(id="scene-editor-prompt")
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
                    with Horizontal(id="persona-remove-row"):
                        yield Select(
                            [],
                            id="persona-remove-select",
                            prompt="Choose a persona to remove",
                        )
                        yield Button("Remove", id="persona-remove-btn")
                with Vertical(id="opening-section"):
                    yield Label("AI speaks first")
                    with Horizontal(id="opening-row"):
                        yield Switch(id="opening-enabled")
                    yield TextArea(
                        id="opening-prompt",
                        placeholder="Leave empty to let the AI write the opening",
                    )
            with Horizontal(id="scene-editor-buttons"):
                yield Button("Save", variant="primary", id="scene-save-btn")
                yield Button("Back", id="scene-back-btn")
        yield Footer()

    def _template_options(self) -> list[tuple[str, str]]:
        options: list[tuple[str, str]] = []
        for template in self._templates:
            label = f"{template.name} (bundled)" if template.builtin else template.name
            options.append((label, template.name))
        return options

    def _find_template(self, name: str) -> ChatTemplate | None:
        for template in self._templates:
            if template.name == name:
                return template
        return None

    def on_mount(self) -> None:
        self._templates = list_templates()
        settings = self.app.settings
        wanted = settings.default_template
        target: str | None = None
        if self._find_template(wanted) is not None:
            target = wanted
        elif self._find_template(DEFAULT_PROMPT) is not None:
            target = DEFAULT_PROMPT
        elif self._templates:
            target = self._templates[0].name
        select = self.query_one("#template-select", Select)
        select.set_options(self._template_options())
        if target is not None:
            select.value = target
            self._load_template(target)
        else:
            self._new_draft()
        select.focus()

    def _mode(self) -> str:
        value = self.query_one("#scene-mode-select", Select).value
        return value if value in (MODE_CHAT, MODE_SCENE) else MODE_CHAT

    def _sync_mode_ui(self) -> None:
        """Personas are only relevant in Scene mode."""
        self.query_one("#persona-section").display = self._mode() == MODE_SCENE

    def _opening_enabled(self) -> bool:
        return bool(self.query_one("#opening-enabled", Switch).value)

    def _sync_opening_ui(self) -> None:
        """The opening text is only relevant while the AI speaks first."""
        self.query_one("#opening-prompt", TextArea).display = self._opening_enabled()

    def _sync_persona_remove_button(self) -> None:
        select = self.query_one("#persona-remove-select", Select)
        self.query_one("#persona-remove-btn", Button).disabled = (
            not self._editable or not isinstance(select.value, str)
        )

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
        remove_select = self.query_one("#persona-remove-select", Select)
        remove_select.set_options(
            [(persona.name, persona.name) for persona in self._personas]
        )
        remove_select.disabled = not self._editable or not self._personas
        self._sync_persona_remove_button()

    def _set_editable(self, editable: bool) -> None:
        self._editable = editable
        self.query_one("#template-name", Input).disabled = not editable
        self.query_one("#scene-mode-select", Select).disabled = not editable
        self.query_one("#scene-editor-prompt", TextArea).read_only = not editable
        self.query_one("#opening-enabled", Switch).disabled = not editable
        self.query_one("#opening-prompt", TextArea).read_only = not editable
        self.query_one("#persona-name", Input).disabled = not editable
        self.query_one("#persona-description", Input).disabled = not editable
        self.query_one("#persona-add-btn", Button).disabled = not editable
        self.query_one("#scene-save-btn", Button).disabled = not editable
        self.query_one("#template-delete-btn", Button).disabled = (
            not editable or self._editing_name is None
        )
        remove_select = self.query_one("#persona-remove-select", Select)
        remove_select.disabled = not editable or not self._personas
        self._sync_persona_remove_button()

    def _show_template(self, template: ChatTemplate) -> None:
        self._editing_name = None if template.builtin else template.name
        self._is_builtin = template.builtin
        self._personas = [
            ScenePersona(persona.name, persona.description)
            for persona in template.personas
        ]
        self.query_one("#template-name", Input).value = template.name
        self.query_one("#scene-mode-select", Select).value = (
            template.mode if template.mode in (MODE_CHAT, MODE_SCENE) else MODE_CHAT
        )
        self.query_one("#scene-editor-prompt", TextArea).load_text(template.prompt)
        self.query_one("#opening-enabled", Switch).value = template.ai_opens
        self.query_one("#opening-prompt", TextArea).load_text(template.opening_prompt)
        self._refresh_cast()
        self._sync_mode_ui()
        self._sync_opening_ui()
        self._set_editable(not template.builtin)
        if template.builtin:
            status = (
                "Bundled preset (read-only). Duplicate it to create an editable template."
            )
        else:
            status = f"Editing template '{template.name}'."
        self.query_one("#template-status", Static).update(status)

    def _load_template(self, name: str) -> None:
        template = self._find_template(name)
        if template is not None:
            self._show_template(template)

    def _load_draft(
        self,
        *,
        name: str,
        mode: str,
        prompt: str,
        personas: list[ScenePersona],
        status: str,
        ai_opens: bool = False,
        opening_prompt: str = "",
    ) -> None:
        self._editing_name = None
        self._is_builtin = False
        self._personas = [ScenePersona(p.name, p.description) for p in personas]
        select = self.query_one("#template-select", Select)
        select.value = Select.NULL
        self.query_one("#template-name", Input).value = name
        self.query_one("#scene-mode-select", Select).value = (
            mode if mode in (MODE_CHAT, MODE_SCENE) else MODE_CHAT
        )
        self.query_one("#scene-editor-prompt", TextArea).load_text(prompt)
        self.query_one("#opening-enabled", Switch).value = ai_opens
        self.query_one("#opening-prompt", TextArea).load_text(opening_prompt)
        self._refresh_cast()
        self._sync_mode_ui()
        self._sync_opening_ui()
        self._set_editable(True)
        self.query_one("#template-status", Static).update(status)

    def _new_draft(self) -> None:
        self._load_draft(
            name="",
            mode=MODE_CHAT,
            prompt="",
            personas=[],
            status="New template (unsaved).",
        )

    def _duplicate_current(self) -> None:
        current_name = self.query_one("#template-name", Input).value.strip()
        base_name = current_name or "Template"
        copy_name = suggested_copy_name(base_name)
        self._load_draft(
            name=copy_name,
            mode=self._mode(),
            prompt=self.query_one("#scene-editor-prompt", TextArea).text,
            personas=self._personas,
            status=f"New template (unsaved copy of '{base_name}').",
            ai_opens=self._opening_enabled(),
            opening_prompt=self.query_one("#opening-prompt", TextArea).text,
        )

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value is Select.NULL:
            return
        if event.select.id == "template-select":
            self._load_template(str(event.value))
        elif event.select.id == "scene-mode-select":
            self._sync_mode_ui()
        elif event.select.id == "persona-remove-select":
            self._sync_persona_remove_button()

    def on_switch_changed(self, event: Switch.Changed) -> None:
        if event.switch.id == "opening-enabled":
            self._sync_opening_ui()

    def action_go_back(self) -> None:
        self.app.pop_screen()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "template-new-btn":
            self._new_draft()
        elif button_id == "template-duplicate-btn":
            self._duplicate_current()
        elif button_id == "template-delete-btn":
            self._delete_current()
        elif button_id == "persona-add-btn":
            self._add_persona()
        elif button_id == "persona-remove-btn":
            self._remove_persona()
        elif button_id == "scene-save-btn":
            self._save()
        elif button_id == "scene-back-btn":
            self.app.pop_screen()

    def _add_persona(self) -> None:
        name = self.query_one("#persona-name", Input).value.strip()
        if not name:
            self.app.notify("Persona name is required.", severity="error")
            return
        description = self.query_one("#persona-description", Input).value.strip()
        self._personas.append(ScenePersona(name=name, description=description))
        self.query_one("#persona-name", Input).clear()
        self.query_one("#persona-description", Input).clear()
        self._refresh_cast()

    def _remove_persona(self) -> None:
        selected = self.query_one("#persona-remove-select", Select).value
        if not isinstance(selected, str):
            self.app.notify("Choose a persona to remove.", severity="error")
            return
        for index, persona in enumerate(self._personas):
            if persona.name == selected:
                del self._personas[index]
                break
        else:
            self.app.notify("Choose a persona to remove.", severity="error")
            return
        self._refresh_cast()

    def _reload_options(self, selected: str | None) -> None:
        self._templates = list_templates()
        select = self.query_one("#template-select", Select)
        select.set_options(self._template_options())
        if selected and self._find_template(selected) is not None:
            select.value = selected
        else:
            select.value = Select.NULL

    def _persist_default(self, name: str) -> None:
        try:
            self.app.update_settings(
                replace(self.app.settings, default_template=name)
            )
        except OSError as error:
            self.app.notify(
                f"Could not update the default template: {error}",
                severity="warning",
            )

    def _save(self) -> None:
        name = self.query_one("#template-name", Input).value
        mode = self._mode()
        prompt = self.query_one("#scene-editor-prompt", TextArea).text
        template = ChatTemplate(
            name=name,
            mode=mode,
            prompt=prompt,
            personas=[ScenePersona(p.name, p.description) for p in self._personas],
            ai_opens=self._opening_enabled(),
            opening_prompt=self.query_one("#opening-prompt", TextArea).text,
        )
        previous_name = self._editing_name
        try:
            saved = save_template(template, original_name=previous_name)
        except ValueError as error:
            self.app.notify(str(error), severity="error")
            return
        except OSError as error:
            self.app.notify(f"Could not save template: {error}", severity="error")
            return
        if (
            previous_name is not None
            and previous_name != saved.name
            and self.app.settings.default_template == previous_name
        ):
            self._persist_default(saved.name)
        self._reload_options(saved.name)
        self._load_template(saved.name)
        self.app.notify(f"Saved template \"{saved.name}\".", severity="information")

    def _delete_current(self) -> None:
        if self._is_builtin:
            self.app.notify("Bundled presets cannot be deleted.", severity="error")
            return
        name = self._editing_name
        if name is None:
            self.app.notify("There is no saved template to delete.", severity="error")
            return
        try:
            deleted = delete_template(name)
        except OSError as error:
            self.app.notify(f"Could not delete template: {error}", severity="error")
            return
        if not deleted:
            self.app.notify(f"Could not delete template \"{name}\".", severity="error")
            return
        remaining = list_templates()
        names = {template.name for template in remaining}
        fallback: str | None = None
        if self.app.settings.default_template == name:
            if DEFAULT_PROMPT in names:
                fallback = DEFAULT_PROMPT
            elif remaining:
                fallback = remaining[0].name
            else:
                fallback = DEFAULT_PROMPT
            self._persist_default(fallback)
        target = fallback
        if target is None or target not in names:
            current = self.app.settings.default_template
            if current in names:
                target = current
            elif DEFAULT_PROMPT in names:
                target = DEFAULT_PROMPT
            elif remaining:
                target = remaining[0].name
            else:
                target = None
        self._reload_options(target)
        if target is not None:
            self._load_template(target)
        else:
            self._new_draft()
        self.app.notify(f"Deleted template \"{name}\".", severity="information")
