"""KUDOS application: theme, global CSS, and screen navigation."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from textual import work
from textual.app import App
from textual.binding import Binding
from textual.theme import Theme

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
        self._theme_loaded = False

    def on_mount(self) -> None:
        self.register_theme(KUDOS_THEME)
        requested = self.settings.theme.strip() or "kudos"
        if self.get_theme(requested) is None:
            requested = "kudos"
        self.theme = requested
        self._theme_loaded = True
        if requested != self.settings.theme:
            self.settings = replace(self.settings, theme=requested)
            try:
                save_settings(self.settings)
            except OSError:
                pass
        self.theme_changed_signal.subscribe(self, self._on_theme_changed)
        self.push_screen(MenuScreen())

    def _on_theme_changed(self, theme: Theme) -> None:
        if not self._theme_loaded or theme.name == self.settings.theme:
            return
        self.settings = replace(self.settings, theme=theme.name)
        try:
            save_settings(self.settings)
        except OSError as error:
            try:
                self.notify(f"Could not save theme: {error}", severity="error")
            except Exception:
                pass

    def update_settings(self, settings: Settings) -> None:
        """Persist settings changed from the settings screen."""
        self.settings = settings
        save_settings(settings)

    def make_storage(self, directory: Path) -> ChatStorage:
        return ChatStorage(directory)