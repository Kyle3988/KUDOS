"""KUDOS application: theme, global CSS, and screen navigation."""

from __future__ import annotations

from pathlib import Path

from textual import work
from textual.app import App
from textual.binding import Binding

from kudos.config import PROJECT_ROOT, Settings, load_settings, save_settings
from kudos.core.storage import ChatStorage
from kudos.ui.screens.menu_screen import MenuScreen
from kudos.ui.theme import KUDOS_THEME

CHATS_DIRECTORY = PROJECT_ROOT / "saved chats"


class KudosApp(App):
    """Root application object; owns settings and chat storage."""

    CSS = """
    Screen {
        background: $background;
    }
    """

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit", priority=True),
    ]

    TITLE = "KUDOS"
    SUB_TITLE = "local AI companion"

    def __init__(self, chats_directory: Path = CHATS_DIRECTORY) -> None:
        super().__init__()
        self.settings: Settings = load_settings()
        self.storage = ChatStorage(chats_directory)

    def on_mount(self) -> None:
        self.register_theme(KUDOS_THEME)
        self.theme = "kudos"
        self.push_screen(MenuScreen())

    def update_settings(self, settings: Settings) -> None:
        """Persist settings changed from the settings screen."""
        self.settings = settings
        save_settings(settings)

    def make_storage(self, directory: Path) -> ChatStorage:
        return ChatStorage(directory)