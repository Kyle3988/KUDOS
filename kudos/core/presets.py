"""Bundled system-prompt presets.

Presets are plain Markdown files shipped under kudos/presets/. The name shown
in the UI is the file stem. Users may edit any preset text before starting a
chat; edits are not written back to the bundled files.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "presets"


@dataclass(frozen=True)
class Preset:
    name: str
    content: str


def list_presets(directory: Path = BUILTIN_DIR) -> list[Preset]:
    """List bundled presets sorted alphabetically."""
    presets: list[Preset] = []
    if not directory.exists():
        return presets
    for path in sorted(directory.glob("*.md")):
        try:
            content = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if content:
            presets.append(Preset(path.stem, content))
    return presets


def load_preset(name: str, directory: Path = BUILTIN_DIR) -> Preset:
    path = directory / f"{name}.md"
    content = path.read_text(encoding="utf-8").strip()
    if not content:
        raise ValueError(f"Preset is empty: {name}")
    return Preset(name, content)