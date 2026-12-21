"""Rewind picker: choose a transcript message to rewind to or fork from."""

from __future__ import annotations

from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Header, Label, Static

from kudos.core.session import ChatSession, TranscriptEntry, transcript_entries


class RewindScreen(Screen):
    """List visible transcript messages and offer Rewind / Fork actions."""

    CSS = """
    #rewind-wrap {
        width: 100%;
        height: 1fr;
        padding: 0 4;
    }
    #rewind-title {
        width: 100%;
        height: 1;
        text-style: bold;
        color: $primary;
    }
    #rewind-hint {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-bottom: 1;
    }
    #rewind-table {
        width: 100%;
        height: 1fr;
        min-height: 4;
        border: round $border;
    }
    #rewind-summary {
        width: 100%;
        height: 7;
        margin-top: 1;
        padding: 0 1;
        border: round $border;
        color: $text-muted;
        overflow-y: auto;
    }
    #rewind-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #rewind-buttons Button {
        width: 18;
        margin: 0 1;
    }
    """

    BINDINGS = [Binding("escape", "go_back", "Back", priority=True)]

    def __init__(self, session: ChatSession, chat_screen) -> None:
        super().__init__()
        self.session = session
        self._chat_screen = chat_screen
        self._entries: list[TranscriptEntry] = []
        self._entries_by_index: dict[int, TranscriptEntry] = {}
        self._row_indices: dict[str, int] = {}
        self._confirming = False

    def compose(self):
        yield Header(show_clock=True)
        with Vertical(id="rewind-wrap"):
            yield Label("Rewind or fork from a message", id="rewind-title")
            yield Label(
                "Pick a transcript message, then Rewind (destructive) or Fork "
                "(new chat).",
                id="rewind-hint",
            )
            yield DataTable(id="rewind-table", cursor_type="row")
            yield Static("", id="rewind-summary")
            with Horizontal(id="rewind-buttons"):
                yield Button("Rewind", variant="warning", id="rewind-btn", disabled=True)
                yield Button("Fork here", variant="primary", id="fork-btn", disabled=True)
                yield Button("Cancel", id="cancel-rewind")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#rewind-table", DataTable)
        table.add_columns("Speaker", "Message")
        self._entries = transcript_entries(self.session.messages)
        self._entries_by_index = {entry.index: entry for entry in self._entries}
        self._row_indices = {}
        for entry in self._entries:
            row_key = table.add_row(
                self._actor_label(entry),
                entry.preview,
                key=str(entry.index),
            )
            self._row_indices[str(row_key)] = entry.index
        self._sync_selection()
        table.focus()

    def _actor_label(self, entry: TranscriptEntry) -> str:
        if entry.role == "user":
            return "You"
        if entry.speaker is not None:
            persona = self.session.persona_by_id(entry.speaker)
            return persona.name if persona is not None else entry.speaker
        return "Narrator" if self.session.is_scene() else "Assistant"

    def _selected_entry(self) -> TranscriptEntry | None:
        table = self.query_one("#rewind-table", DataTable)
        if table.row_count == 0 or not table.is_valid_coordinate(
            table.cursor_coordinate
        ):
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate)
        if key is None or key.row_key is None:
            return None
        index = self._row_indices.get(str(key.row_key))
        if index is None:
            return None
        return self._entries_by_index.get(index)

    def _sync_selection(self) -> None:
        entry = self._selected_entry()
        has_selection = entry is not None
        self.query_one("#rewind-btn", Button).disabled = not has_selection
        self.query_one("#fork-btn", Button).disabled = not has_selection
        self._confirming = False
        self.query_one("#rewind-btn", Button).label = "Rewind"
        self._update_summary()

    def _update_summary(self) -> None:
        summary = self.query_one("#rewind-summary", Static)
        entry = self._selected_entry()
        if entry is None:
            summary.update(
                "No messages to rewind to."
                if not self._entries
                else "Select a message."
            )
            return
        try:
            plan = self.session.preview_rewind(entry.index)
        except ValueError as error:
            summary.update(str(error))
            return
        lines: list[str] = []
        if self._confirming:
            lines.append("Confirm destructive rewind - this cannot be undone.")
        lines.append(
            f"Selected: {self._actor_label(entry)} - {entry.preview}"
        )
        lines.append(
            "Removes "
            f"{plan.removed_messages} message(s) and "
            f"{plan.removed_memories} auto-summary memory(ies)."
        )
        if plan.restored_user_text is not None:
            restored = " ".join(plan.restored_user_text.split())
            if len(restored) > 80:
                restored = restored[:77].rstrip() + "..."
            lines.append(f'Input will be prefilled with: "{restored}"')
        else:
            lines.append("Input will stay empty.")
        lines.append(
            "Rewind changes this chat. Fork creates a new chat and keeps this one."
        )
        summary.update("\n".join(lines))

    def on_data_table_row_highlighted(self) -> None:
        self._sync_selection()

    def on_data_table_row_selected(self) -> None:
        self._sync_selection()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        entry = self._selected_entry()
        if button_id == "cancel-rewind":
            if self._confirming:
                self._sync_selection()
            else:
                self.app.pop_screen()
            return
        if entry is None:
            return
        if button_id == "rewind-btn":
            if not self._confirming:
                self._confirming = True
                self.query_one("#rewind-btn", Button).label = "Confirm rewind"
                self._update_summary()
                return
            await self._apply("rewind", entry)
        elif button_id == "fork-btn":
            await self._apply("fork", entry)

    async def _apply(self, action: str, entry: TranscriptEntry) -> None:
        chat_screen = self._chat_screen
        self.app.pop_screen()
        if action == "rewind":
            await chat_screen.apply_rewind(entry.index)
        else:
            await chat_screen.apply_fork(entry.index)

    def action_go_back(self) -> None:
        if self._confirming:
            self._sync_selection()
        else:
            self.app.pop_screen()
