"""Bundled system-prompt presets.

Presets are plain Markdown files shipped under kudos/presets/. The name shown
in the UI is the file stem. Edits are not written back to the bundled files.

A preset may start with a simple front-matter block to opt into Scene mode
and declare its starting cast::

    ---
    mode: scene
    persona: Jane Doe | A one-sentence description.
    ---

Files without front matter remain 1:1 chat presets.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from kudos.config import ScenePersona
from kudos.core.session import MODE_CHAT, MODE_SCENE

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "presets"


@dataclass(frozen=True)
class Preset:
    name: str
    content: str
    mode: str = MODE_CHAT
    personas: tuple[ScenePersona, ...] = ()


def _parse_preset(raw: str) -> tuple[str, str, tuple[ScenePersona, ...]]:
    """Split optional front matter from *raw* and return (content, mode, cast)."""
    lines = raw.splitlines()
    mode = MODE_CHAT
    personas: list[ScenePersona] = []
    body_start = 0
    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                header = lines[1:index]
                body_start = index + 1
                seen: set[str] = set()
                for line in header:
                    key, separator, value = line.partition(":")
                    if not separator:
                        continue
                    key = key.strip().lower()
                    value = value.strip()
                    if key == "mode":
                        mode = value if value in (MODE_CHAT, MODE_SCENE) else MODE_CHAT
                    elif key in ("persona", "personas"):
                        name, _, description = value.partition("|")
                        name = name.strip()
                        if not name or name.casefold() in seen:
                            continue
                        seen.add(name.casefold())
                        personas.append(
                            ScenePersona(
                                name=name,
                                description=description.strip(),
                            )
                        )
                break
    content = "\n".join(lines[body_start:]).strip()
    if mode != MODE_SCENE:
        personas = []
    return content, mode, tuple(personas)


def list_presets(directory: Path = BUILTIN_DIR) -> list[Preset]:
    """List bundled presets sorted alphabetically."""
    presets: list[Preset] = []
    if not directory.exists():
        return presets
    for path in sorted(directory.glob("*.md")):
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            continue
        content, mode, personas = _parse_preset(raw)
        if content:
            presets.append(Preset(path.stem, content, mode, personas))
    return presets


def load_preset(name: str, directory: Path = BUILTIN_DIR) -> Preset:
    path = directory / f"{name}.md"
    content, mode, personas = _parse_preset(path.read_text(encoding="utf-8"))
    if not content:
        raise ValueError(f"Preset is empty: {name}")
    return Preset(name, content, mode, personas)