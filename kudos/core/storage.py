"""JSON chat storage: list, save, load, delete conversations on disk."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from kudos import paths
from kudos.core.session import ChatSession


class ChatStorage:
    """Persists ChatSession objects as one JSON file per chat.

    Filenames are derived from the chat title (sanitized); the stable chat_id
    inside each file is the canonical identity. Writes are atomic: a temporary
    file is renamed into place with os.replace.
    """

    def __init__(self, directory: Path | None = None):
        self.directory = (
            Path(directory) if directory is not None else paths.get_chats_dir()
        )
        self.directory.mkdir(parents=True, exist_ok=True)

    def list_chats(self) -> list[ChatSession]:
        """Return all loadable chats, most recently updated first."""
        chats: list[ChatSession] = []
        for path in sorted(self.directory.glob("*.json")):
            try:
                chats.append(self._load_path(path))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
        return sorted(chats, key=lambda chat: chat.updated_at, reverse=True)

    def save(self, chat: ChatSession) -> Path:
        """Persist a chat, removing any stale file from a previous title."""
        chat.touch()
        path = self.directory / f"{self._filename_for_title(chat.title)}.json"
        self._remove_other_files_for(chat.chat_id, keep=path)
        self._write_atomic(path, chat)
        return path

    def load(self, chat_id: str) -> ChatSession:
        for path in sorted(self.directory.glob("*.json")):
            try:
                chat = self._load_path(path)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            if chat.chat_id == chat_id:
                return chat
        raise FileNotFoundError(f"No saved chat found for id: {chat_id}")

    def delete(self, chat_id: str) -> bool:
        """Delete the chat file with the given id. Returns True if removed."""
        for path in sorted(self.directory.glob("*.json")):
            try:
                chat = self._load_path(path)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            if chat.chat_id == chat_id:
                path.unlink(missing_ok=True)
                return True
        return False

    def find_path(self, chat_id: str) -> Path | None:
        for path in sorted(self.directory.glob("*.json")):
            try:
                chat = self._load_path(path)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            if chat.chat_id == chat_id:
                return path
        return None

    def _remove_other_files_for(self, chat_id: str, keep: Path) -> None:
        for path in self.directory.glob("*.json"):
            if path == keep:
                continue
            try:
                chat = self._load_path(path)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            if chat.chat_id == chat_id:
                path.unlink(missing_ok=True)

    def _write_atomic(self, path: Path, chat: ChatSession) -> None:
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(chat.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        if os.name == "posix":
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
        os.replace(temporary, path)

    @staticmethod
    def _load_path(path: Path) -> ChatSession:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Chat file must contain a JSON object")
        return ChatSession.from_dict(data)

    @staticmethod
    def _filename_for_title(title: str) -> str:
        filename = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "", title.strip())
        filename = re.sub(r"\s+", " ", filename).strip(" .")
        return filename or "Untitled chat"