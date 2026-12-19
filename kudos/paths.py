"""Per-user OS directories for KUDOS configuration and user data.

No third-party dependency (notably not ``platformdirs``): the small platform
mapping below uses only the standard library. Resolution happens at call time
so environment overrides and tests take effect dynamically.

- ``KUDOS_CONFIG_DIR`` / ``KUDOS_DATA_DIR`` override everything.
- Linux: ``$XDG_CONFIG_HOME/kudos`` and ``$XDG_DATA_HOME/kudos`` with
  ``~/.config/kudos`` and ``~/.local/share/kudos`` fallbacks.
- macOS: ``~/Library/Application Support/KUDOS``.
- Windows: ``%APPDATA%\\KUDOS`` for config and ``%LOCALAPPDATA%\\KUDOS``
  (falling back to ``%APPDATA%``) for data.

Legacy data stored next to the program (``settings.json``, ``saved chats/``,
``prompts/``) is copied into the user directories on startup when the new
locations are empty; the legacy files are never deleted.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "kudos"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
"""Program/package parent directory; used only to find legacy user data."""


def _override(name: str) -> Path | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    return Path(raw).expanduser()


def get_config_dir() -> Path:
    """Return the per-user configuration directory."""
    override = _override("KUDOS_CONFIG_DIR")
    if override is not None:
        return override
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or str(
            Path.home() / "AppData" / "Roaming"
        )
        return Path(base) / "KUDOS"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "KUDOS"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME


def get_data_dir() -> Path:
    """Return the per-user content/data directory."""
    override = _override("KUDOS_DATA_DIR")
    if override is not None:
        return override
    if sys.platform.startswith("win"):
        base = (
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("APPDATA")
            or str(Path.home() / "AppData" / "Local")
        )
        return Path(base) / "KUDOS"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "KUDOS"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_NAME


# Friendly aliases used by callers/tests.
config_dir = get_config_dir
data_dir = get_data_dir


def get_settings_path() -> Path:
    return get_config_dir() / "settings.json"


def get_chats_dir() -> Path:
    return get_data_dir() / "chats"


def get_prompts_dir() -> Path:
    return get_data_dir() / "prompts"


def get_templates_path() -> Path:
    return get_data_dir() / "templates.json"


chats_dir = get_chats_dir
prompts_dir = get_prompts_dir
templates_path = get_templates_path


def shorten_path(path: Path) -> str:
    """Render a path with the user's home shortened to ``~`` when possible."""
    try:
        return "~/" + str(Path(path).expanduser().relative_to(Path.home()))
    except ValueError:
        return str(path)


def _copy_atomic(source: Path, destination: Path, *, private: bool = False) -> bool:
    """Copy one file into place without ever exposing a partial destination."""
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, temporary)
        if private and os.name == "posix":
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
        os.replace(temporary, destination)
        return True
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def migrate_legacy_data(
    project_root: Path | None = None,
    config_dir: Path | None = None,
    data_dir: Path | None = None,
) -> list[Path]:
    """Copy legacy project-root data into the user directories when empty.

    Only copies when the new location has no corresponding data yet. Legacy
    files stay untouched (never deleted); individual copy failures are ignored
    so a partial migration can never prevent startup.
    """
    legacy_root = Path(project_root) if project_root is not None else PROJECT_ROOT
    target_config = Path(config_dir) if config_dir is not None else get_config_dir()
    target_data = Path(data_dir) if data_dir is not None else get_data_dir()
    migrated: list[Path] = []

    legacy_settings = legacy_root / "settings.json"
    new_settings = target_config / "settings.json"
    if legacy_settings.is_file() and not new_settings.exists():
        if _copy_atomic(legacy_settings, new_settings, private=True):
            migrated.append(new_settings)

    legacy_chats = legacy_root / "saved chats"
    new_chats = target_data / "chats"
    if legacy_chats.is_dir():
        try:
            has_chats = new_chats.is_dir() and any(new_chats.glob("*.json"))
        except OSError:
            has_chats = True
        if not has_chats:
            try:
                sources = sorted(legacy_chats.glob("*.json"))
            except OSError:
                sources = []
            for source in sources:
                destination = new_chats / source.name
                if destination.exists():
                    continue
                if _copy_atomic(source, destination):
                    migrated.append(destination)

    legacy_prompts = legacy_root / "prompts"
    new_prompts = target_data / "prompts"
    if legacy_prompts.is_dir():
        try:
            has_prompts = new_prompts.is_dir() and any(new_prompts.glob("*.md"))
        except OSError:
            has_prompts = True
        if not has_prompts:
            try:
                sources = sorted(legacy_prompts.glob("*.md"))
            except OSError:
                sources = []
            for source in sources:
                destination = new_prompts / source.name
                if destination.exists():
                    continue
                if _copy_atomic(source, destination):
                    migrated.append(destination)
    return migrated
