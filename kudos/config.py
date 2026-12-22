"""Persisted application settings (settings.json in the user config directory).

Settings cover the OpenAI-compatible endpoint, optional API key, model,
default chat template selection, theme, and context-compaction counts. Uses
the per-user config directory from :mod:`kudos.paths`; an explicit path can
always be injected for tests.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from kudos import paths

PROJECT_ROOT = paths.PROJECT_ROOT
_DEFAULT_SETTINGS_PATH = paths.get_settings_path()
SETTINGS_PATH = _DEFAULT_SETTINGS_PATH
"""Compatibility snapshot; resolution is dynamic unless this is patched."""

DEFAULT_ENDPOINT = "http://localhost:11434/v1"
DEFAULT_MODEL = "gemma4-64k"
DEFAULT_PROMPT = "Kudos default"
"""Bundled preset used for new chats when no explicit default was chosen."""

DEFAULT_TEMPLATE = DEFAULT_PROMPT
"""Default template name for new chats."""

CUSTOM_PROMPT = "custom"
"""Legacy v0.1.x/v0.2.0 sentinel for the old free-text default prompt."""

DEFAULT_MESSAGE_THRESHOLD = 35
"""Compact context when active message count exceeds this (0 disables)."""

DEFAULT_COMPACTION_WINDOW = 6
"""Oldest messages summarized/compacted per pass when over the threshold."""

DEFAULT_AUTO_CONTINUE_DELAY = 30.0
"""Seconds of user silence before an automatic continuation turn (when enabled)."""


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


def parse_auto_continue_delay(
    value: object, default: float = DEFAULT_AUTO_CONTINUE_DELAY
) -> float:
    """Parse a positive delay in seconds; invalid values fall back."""
    if isinstance(value, bool):
        return default
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed) or parsed <= 0:
        return default
    return parsed


def parse_bool(value: object, default: bool = False) -> bool:
    """Parse a persisted boolean, accepting common string spellings."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        cleaned = value.strip().lower()
        if cleaned in ("true", "1", "yes", "on"):
            return True
        if cleaned in ("false", "0", "no", "off", ""):
            return False
    return default


def format_auto_continue_delay(delay: float) -> str:
    """Render a delay without a trailing ``.0`` for whole seconds."""
    return f"{delay:g}"


@dataclass
class ScenePersona:
    """A persona configured in a Scene-mode chat template."""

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

    default_template: str = DEFAULT_TEMPLATE
    """Name of the template selected for new chats in SetupScreen."""

    message_threshold: int = DEFAULT_MESSAGE_THRESHOLD
    """Active-message count above which older context is compacted (0 = off)."""

    compaction_window: int = DEFAULT_COMPACTION_WINDOW
    """How many oldest messages one compaction pass summarizes."""

    auto_continue: bool = False
    """Automatically continue the chat after a period without user input."""

    auto_continue_delay: float = DEFAULT_AUTO_CONTINUE_DELAY
    """Seconds of user silence before an automatic continuation turn."""

    def normalized_endpoint(self) -> str:
        return self.endpoint.strip().rstrip("/")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Settings:
        default_template = str(data.get("default_template") or "").strip()
        if not default_template:
            # v0.2.0-v1.5.0 stored the selected prompt name in default_prompt;
            # v0.1.x stored free text in system_prompt. Migration converts the
            # free-text/custom cases into a template and updates this name.
            legacy = str(data.get("default_prompt") or "").strip()
            if legacy and legacy not in (CUSTOM_PROMPT, "Custom"):
                default_template = legacy
        if not default_template:
            default_template = DEFAULT_TEMPLATE
        return cls(
            endpoint=str(data.get("endpoint") or DEFAULT_ENDPOINT),
            theme=str(data.get("theme") or "kudos").strip() or "kudos",
            model=str(data.get("model") or DEFAULT_MODEL),
            api_key=str(data.get("api_key") or ""),
            default_template=default_template,
            message_threshold=parse_message_threshold(
                data.get("message_threshold", DEFAULT_MESSAGE_THRESHOLD)
            ),
            compaction_window=parse_compaction_window(
                data.get("compaction_window", DEFAULT_COMPACTION_WINDOW)
            ),
            auto_continue=parse_bool(data.get("auto_continue"), False),
            auto_continue_delay=parse_auto_continue_delay(
                data.get("auto_continue_delay", DEFAULT_AUTO_CONTINUE_DELAY)
            ),
        )


DEFAULT_SETTINGS = Settings()


def _default_settings_path() -> Path:
    if Path(SETTINGS_PATH) != _DEFAULT_SETTINGS_PATH:
        return Path(SETTINGS_PATH)
    return paths.get_settings_path()


def resolve_settings_path() -> Path:
    """Return the settings path used by load_settings/save_settings."""
    return _default_settings_path()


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
