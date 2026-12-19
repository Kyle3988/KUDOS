"""User-managed system prompt library (the user data prompts/ directory).

Saved prompts are plain Markdown files (``Name.md``) authored by the user,
stored under the per-user data directory from :mod:`kudos.paths`. This module
mirrors :mod:`kudos.core.presets` (list / load / save / delete) but for the
user library instead of the bundled presets.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from kudos import paths

_DEFAULT_PROMPTS_DIR = paths.get_prompts_dir()
PROMPTS_DIR = _DEFAULT_PROMPTS_DIR
"""Default resolved dynamically unless tests patch this module attribute."""


@dataclass(frozen=True)
class SavedPrompt:
    name: str
    content: str


def _resolve_dir(directory: Path | None) -> Path:
    # Resolved at call time (not at definition time) so tests can point the
    # library at a temporary directory by patching PROMPTS_DIR, and default
    # resolution follows the current environment/user directories.
    if directory is not None:
        return Path(directory)
    if Path(PROMPTS_DIR) != _DEFAULT_PROMPTS_DIR:
        return Path(PROMPTS_DIR)
    return paths.get_prompts_dir()


def _safe_name(name: str) -> str:
    """Strip path separators so a prompt name can never escape the library."""
    return name.replace("/", "-").replace("\\", "-").strip()


def list_prompts(directory: Path | None = None) -> list[SavedPrompt]:
    """List saved prompts sorted alphabetically; skips empty/unreadable files."""
    prompts: list[SavedPrompt] = []
    prompts_dir = _resolve_dir(directory)
    if not prompts_dir.exists():
        return prompts
    for path in sorted(prompts_dir.glob("*.md")):
        try:
            content = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if content:
            prompts.append(SavedPrompt(path.stem, content))
    return prompts


def load_prompt(name: str, directory: Path | None = None) -> SavedPrompt:
    path = _resolve_dir(directory) / f"{name}.md"
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        raise ValueError(f"Prompt is empty: {name}")
    return SavedPrompt(name, content)


def save_prompt(name: str, content: str, directory: Path | None = None) -> SavedPrompt:
    """Atomically write the prompt text into the library; returns the saved prompt."""
    safe = _safe_name(name)
    if not safe:
        raise ValueError("Prompt name must not be empty.")
    text = content.strip()
    if not text:
        raise ValueError("Prompt text must not be empty.")
    prompts_dir = _resolve_dir(directory)
    prompts_dir.mkdir(parents=True, exist_ok=True)
    path = prompts_dir / f"{safe}.md"
    temporary = path.with_suffix(".md.tmp")
    temporary.write_text(text + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return SavedPrompt(safe, text)


def delete_prompt(name: str, directory: Path | None = None) -> bool:
    """Delete a saved prompt; returns False when it does not exist."""
    path = _resolve_dir(directory) / f"{name}.md"
    try:
        path.unlink()
    except OSError:
        return False
    return True