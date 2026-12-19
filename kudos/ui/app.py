"""KUDOS application: theme, global CSS, and screen navigation."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from textual import work
from textual.app import App
from textual.binding import Binding
from textual.theme import Theme

from kudos import paths
from kudos.config import Settings, load_settings, resolve_settings_path, save_settings
from kudos.core.storage import ChatStorage
from kudos.core.templates import migrate_legacy_templates
from kudos.ui.screens.menu_screen import MenuScreen
from kudos.ui.theme import KUDOS_THEME

_DEFAULT_CHATS_DIRECTORY = paths.get_chats_dir()
CHATS_DIRECTORY = _DEFAULT_CHATS_DIRECTORY
"""Compatibility snapshot; resolution is dynamic unless this is patched."""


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

    def __init__(
        self,
        chats_directory: Path | None = None,
        settings_path: Path | None = None,
    ) -> None:
        super().__init__()
        self._settings_path = Path(settings_path) if settings_path is not None else None
        try:
            paths.migrate_legacy_data()
        except Exception:
            # Migration is best-effort and must never prevent startup.
            pass
        if self._settings_path is not None:
            settings_path = self._settings_path
            self.settings: Settings = load_settings(self._settings_path)
        else:
            settings_path = resolve_settings_path()
            self.settings = load_settings()
        try:
            migrated = migrate_legacy_templates(
                self.settings, settings_path=settings_path
            )
        except OSError:
            # Best-effort migration: a read-only/broken data dir must not
            # prevent the app from starting.
            migrated = self.settings
        if migrated != self.settings:
            self.settings = migrated
            try:
                self._save_settings(self.settings)
            except OSError:
                pass
        if chats_directory is None:
            if Path(CHATS_DIRECTORY) != _DEFAULT_CHATS_DIRECTORY:
                chats_directory = Path(CHATS_DIRECTORY)
            else:
                chats_directory = paths.get_chats_dir()
        self.storage = ChatStorage(chats_directory)
        self._theme_loaded = False

    def _save_settings(self, settings: Settings) -> Path:
        if self._settings_path is not None:
            return save_settings(settings, self._settings_path)
        return save_settings(settings)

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
                self._save_settings(self.settings)
            except OSError:
                pass
        self.theme_changed_signal.subscribe(self, self._on_theme_changed)
        self.push_screen(MenuScreen())

    def _on_theme_changed(self, theme: Theme) -> None:
        if not self._theme_loaded or theme.name == self.settings.theme:
            return
        self.settings = replace(self.settings, theme=theme.name)
        try:
            self._save_settings(self.settings)
        except OSError as error:
            try:
                self.notify(f"Could not save theme: {error}", severity="error")
            except Exception:
                pass

    def update_settings(self, settings: Settings) -> None:
        """Persist settings changed from the settings screen."""
        self.settings = settings
        self._save_settings(settings)

    def make_storage(self, directory: Path) -> ChatStorage:
        return ChatStorage(directory)