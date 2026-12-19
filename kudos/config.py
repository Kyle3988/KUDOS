"""Persisted application settings (settings.json in the user config directory).

Settings cover the OpenAI-compatible endpoint, optional API key, model,
default system prompt, theme, context-compaction counts, and the Scene-mode
template (mode, prompt, cast). Uses the per-user config directory from
:mod:`kudos.paths`; an explicit path can always be injected for tests.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from kudos import paths
from kudos.core.session import MODE_CHAT, MODE_SCENE

PROJECT_ROOT = paths.PROJECT_ROOT
_DEFAULT_SETTINGS_PATH = paths.get_settings_path()
SETTINGS_PATH = _DEFAULT_SETTINGS_PATH
"""Compatibility snapshot; resolution is dynamic unless this is patched."""

DEFAULT_ENDPOINT = "http://localhost:11434/v1"
DEFAULT_MODEL = "qwen3:8b"
DEFAULT_PROMPT = "Kudos default"
"""Bundled preset used for new chats when no explicit default was chosen."""

CUSTOM_PROMPT = "custom"
"""Sentinel default_prompt value: use the free-text default_prompt_text."""

DEFAULT_MESSAGE_THRESHOLD = 35
"""Compact context when active message count exceeds this (0 disables)."""

DEFAULT_COMPACTION_WINDOW = 6
"""Oldest messages summarized/compacted per pass when over the threshold."""


def parse_message_threshold(value: object, default: int = DEFAULT_MESSAGE_THRESHOLD) -> int:
    """Parse a non-negative integer message threshold; invalid values fall back."""
    if isinstance(value, bool):
        return default
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


def parse_compaction_window(value: object, default: int = DEFAULT_COMPACTION_WINDOW) -> int:
    """Parse a positive integer compaction window; invalid values fall back."""
    if isinstance(value, bool):
        return default
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


@dataclass
class ScenePersona:
    """A persona configured up front in the Settings scene editor."""

    name: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "description": self.description}

    @classmethod
    def from_dict(cls, data: Any) -> ScenePersona | None:
        if not isinstance(data, dict):
            return None
        name = str(data.get("name") or "").strip()
        if not name:
            return None
        return cls(name=name, description=str(data.get("description") or "").strip())


@dataclass
class Settings:
    """User-configurable settings, persisted as JSON."""

    endpoint: str = DEFAULT_ENDPOINT
    """OpenAI-compatible base URL, e.g. http://localhost:11434/v1"""

    theme: str = "kudos"
    """Selected Textual theme name; restored on startup (defaults to kudos)."""

    model: str = DEFAULT_MODEL
    api_key: str = ""
    """Optional bearer token; most local servers ignore it."""

    default_prompt: str = DEFAULT_PROMPT
    """Name of the bundled preset or saved prompt used for new chats, or
    CUSTOM_PROMPT to use the free-text default_prompt_text instead."""

    default_prompt_text: str = ""
    """Free-text system prompt used when default_prompt is CUSTOM_PROMPT."""

    message_threshold: int = DEFAULT_MESSAGE_THRESHOLD
    """Active-message count above which older context is compacted (0 = off)."""

    compaction_window: int = DEFAULT_COMPACTION_WINDOW
    """How many oldest messages one compaction pass summarizes."""

    mode: str = MODE_CHAT
    """Default conversation mode for new chats: MODE_CHAT or MODE_SCENE."""

    scene_prompt: str = ""
    """System prompt from the Settings scene editor; used for new chats."""

    scene_personas: list[ScenePersona] = field(default_factory=list)
    """Persona cast configured in the Settings scene editor (Scene mode)."""

    def normalized_endpoint(self) -> str:
        return self.endpoint.strip().rstrip("/")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        default_prompt = str(data.get("default_prompt") or DEFAULT_PROMPT)
        prompt_text = str(data.get("default_prompt_text") or "")
        # v0.1.x persisted the default prompt as free text in `system_prompt`;
        # migrate a non-empty legacy value to the custom-text form.
        if "default_prompt" not in data and str(data.get("system_prompt") or ""):
            default_prompt = CUSTOM_PROMPT
            prompt_text = str(data["system_prompt"])
        mode = str(data.get("mode") or MODE_CHAT)
        if mode not in (MODE_CHAT, MODE_SCENE):
            mode = MODE_CHAT
        personas: list[ScenePersona] = []
        raw_personas = data.get("scene_personas")
        if isinstance(raw_personas, list):
            for item in raw_personas:
                persona = ScenePersona.from_dict(item)
                if persona is not None:
                    personas.append(persona)
        return cls(
            endpoint=str(data.get("endpoint") or DEFAULT_ENDPOINT),
            theme=str(data.get("theme") or "kudos").strip() or "kudos",
            model=str(data.get("model") or DEFAULT_MODEL),
            api_key=str(data.get("api_key") or ""),
            default_prompt=default_prompt,
            default_prompt_text=prompt_text,
            message_threshold=parse_message_threshold(
                data.get("message_threshold", DEFAULT_MESSAGE_THRESHOLD)
            ),
            compaction_window=parse_compaction_window(
                data.get("compaction_window", DEFAULT_COMPACTION_WINDOW)
            ),
            mode=mode,
            scene_prompt=str(data.get("scene_prompt") or ""),
            scene_personas=personas,
        )


DEFAULT_SETTINGS = Settings()


def _default_settings_path() -> Path:
    if Path(SETTINGS_PATH) != _DEFAULT_SETTINGS_PATH:
        return Path(SETTINGS_PATH)
    return paths.get_settings_path()


def load_settings(path: Path | None = None) -> Settings:
    """Load settings from disk, falling back to defaults when missing or corrupt."""
    path = _default_settings_path() if path is None else Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    return Settings.from_dict(data)


def save_settings(settings: Settings, path: Path | None = None) -> Path:
    """Atomically persist settings to disk (0600 permissions on POSIX)."""
    path = _default_settings_path() if path is None else Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    if os.name == "posix":
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
    os.replace(temporary, path)
    return path