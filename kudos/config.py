"""Persisted application settings (settings.json at the project root).

V1 keeps settings minimal on purpose: the OpenAI-compatible endpoint, an
optional API key, the model name, and the default system prompt used for new
chats (a bundled preset, a saved prompt, or free text). Everything else
(memory thresholds, tool behavior) is internal.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_PATH = PROJECT_ROOT / "settings.json"

DEFAULT_ENDPOINT = "http://localhost:11434/v1"
DEFAULT_MODEL = "qwen3:8b"
DEFAULT_PROMPT = "Kudos default"
"""Bundled preset used for new chats when no explicit default was chosen."""

CUSTOM_PROMPT = "custom"
"""Sentinel default_prompt value: use the free-text default_prompt_text."""


@dataclass
class Settings:
    """User-configurable settings, persisted as JSON."""

    endpoint: str = DEFAULT_ENDPOINT
    """OpenAI-compatible base URL, e.g. http://localhost:11434/v1"""

    model: str = DEFAULT_MODEL
    api_key: str = ""
    """Optional bearer token; most local servers ignore it."""

    default_prompt: str = DEFAULT_PROMPT
    """Name of the bundled preset or saved prompt used for new chats, or
    CUSTOM_PROMPT to use the free-text default_prompt_text instead."""

    default_prompt_text: str = ""
    """Free-text system prompt used when default_prompt is CUSTOM_PROMPT."""

    def normalized_endpoint(self) -> str:
        return self.endpoint.strip().rstrip("/")

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> Settings:
        default_prompt = str(data.get("default_prompt") or DEFAULT_PROMPT)
        prompt_text = str(data.get("default_prompt_text") or "")
        # v0.1.x persisted the default prompt as free text in `system_prompt`;
        # migrate a non-empty legacy value to the custom-text form.
        if "default_prompt" not in data and str(data.get("system_prompt") or ""):
            default_prompt = CUSTOM_PROMPT
            prompt_text = str(data["system_prompt"])
        return cls(
            endpoint=str(data.get("endpoint") or DEFAULT_ENDPOINT),
            model=str(data.get("model") or DEFAULT_MODEL),
            api_key=str(data.get("api_key") or ""),
            default_prompt=default_prompt,
            default_prompt_text=prompt_text,
        )


DEFAULT_SETTINGS = Settings()


def load_settings(path: Path = SETTINGS_PATH) -> Settings:
    """Load settings from disk, falling back to defaults when missing or corrupt."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    return Settings.from_dict(data)


def save_settings(settings: Settings, path: Path = SETTINGS_PATH) -> Path:
    """Atomically persist settings to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    os.replace(temporary, path)
    return path