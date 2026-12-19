"""Main menu: start a new chat, continue or delete saved chats, open settings."""

from __future__ import annotations

from datetime import datetime

from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Button, DataTable, Footer, Header, Label

from kudos.core.engine import create_engine
from kudos.llm.client import OpenAICompatibleClient
from kudos.ui.screens.chat_screen import ChatScreen
from kudos.ui.screens.settings_screen import SettingsScreen
from kudos.ui.screens.setup_screen import SetupScreen


class MenuScreen(Screen):
    """Landing screen with navigation and the saved-chats table."""

    CSS = """
    #menu-wrap {
        width: 100%;
        height: 1fr;
        padding: 1 4;
        align: center middle;
    }
    #menu-title {
        width: 100%;
        height: 3;
        content-align: center middle;
        text-style: bold;
        color: $primary;
    }
    #menu-subtitle {
        width: 100%;
        height: 1;
        content-align: center middle;
        color: $text-muted;
        margin-bottom: 1;
    }
    #menu-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-bottom: 1;
    }
    #menu-buttons Button {
        width: 18;
        margin: 0 1;
    }
    #saved-label {
        width: 100%;
        height: 1;
        color: $text-muted;
        margin-bottom: 1;
    }
    #chat-table {
        width: 100%;
        height: 1fr;
        min-height: 5;
        border: round $border;
    }
    #saved-buttons {
        width: 100%;
        height: 3;
        align: center middle;
        margin-top: 1;
    }
    #saved-buttons Button {
        width: 18;
        margin: 0 1;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._row_ids: dict[str, str] = {}

    def compose(self):
        yield Header(show_clock=True)
        with Vertical(id="menu-wrap"):
            yield Label("K U D O S", id="menu-title")
            yield Label("a local AI companion", id="menu-subtitle")
            with Horizontal(id="menu-buttons"):
                yield Button("New chat", variant="primary", id="new-chat")
                yield Button("Settings", id="open-settings")
                yield Button("Quit", variant="error", id="quit-app")
            yield Label("Saved chats", id="saved-label")
            yield DataTable(id="chat-table", cursor_type="row")
            with Horizontal(id="saved-buttons"):
                yield Button("Continue", id="continue-chat", disabled=True)
                yield Button("Delete", variant="error", id="delete-chat", disabled=True)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#chat-table", DataTable)
        table.add_columns("Title", "Updated", "Messages")
        self.refresh_table()

    def on_screen_resume(self) -> None:
        self.refresh_table()

    def refresh_table(self) -> None:
        table = self.query_one("#chat-table", DataTable)
        table.clear()
        self._row_ids = {}
        for chat in self.app.storage.list_chats():
            row_key = table.add_row(
                chat.title,
                self._format_time(chat.updated_at),
                str(len(chat.messages)),
                key=chat.chat_id,
            )
            self._row_ids[str(row_key)] = chat.chat_id

    @staticmethod
    def _format_time(iso: str) -> str:
        try:
            moment = datetime.fromisoformat(iso)
        except ValueError:
            return iso
        return moment.strftime("%Y-%m-%d %H:%M")

    def _selected_chat_id(self) -> str | None:
        table = self.query_one("#chat-table", DataTable)
        # An empty table (e.g. after deleting the last chat) has no cell at
        # the cursor coordinate; coordinate_to_cell_key would raise
        # CellDoesNotExist. Guard before querying the cell key.
        if table.row_count == 0 or not table.is_valid_coordinate(table.cursor_coordinate):
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate)
        if key is None or key.row_key is None:
            return None
        return self._row_ids.get(str(key.row_key))

    def _sync_saved_buttons(self) -> None:
        has_selection = self._selected_chat_id() is not None
        self.query_one("#continue-chat", Button).disabled = not has_selection
        self.query_one("#delete-chat", Button).disabled = not has_selection

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._sync_saved_buttons()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._sync_saved_buttons()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "new-chat":
            self.app.push_screen(SetupScreen())
        elif button_id == "open-settings":
            self.app.push_screen(SettingsScreen())
        elif button_id == "quit-app":
            self.app.exit()
        elif button_id == "continue-chat":
            chat_id = self._selected_chat_id()
            if chat_id:
                self._continue_chat(chat_id)
        elif button_id == "delete-chat":
            self._delete_selected()

    def _continue_chat(self, chat_id: str) -> None:
        try:
            session = self.app.storage.load(chat_id)
        except (FileNotFoundError, OSError) as error:
            self.app.notify(f"Could not open chat: {error}", severity="error")
            self.refresh_table()
            return
        settings = self.app.settings
        client = OpenAICompatibleClient(
            settings.normalized_endpoint(), settings.model, settings.api_key
        )
        self.app.push_screen(
            ChatScreen(session, create_engine(client, session, settings))
        )

    def _delete_selected(self) -> None:
        chat_id = self._selected_chat_id()
        if not chat_id:
            return
        if self.app.storage.delete(chat_id):
            self.app.notify("Chat deleted.", severity="information")
        else:
            self.app.notify("Could not delete chat.", severity="error")
        self.refresh_table()
        self._sync_saved_buttons()