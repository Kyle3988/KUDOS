"""Per-user directory resolution and legacy data migration tests."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from kudos import paths
from kudos.config import Settings, load_settings, save_settings
from kudos.core.prompts import list_prompts, save_prompt
from kudos.core.session import ChatSession, Message
from kudos.core.storage import ChatStorage


def test_linux_xdg_defaults(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-c"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-d"))
    assert paths.get_config_dir() == tmp_path / "xdg-c" / "kudos"
    assert paths.get_data_dir() == tmp_path / "xdg-d" / "kudos"
    assert paths.get_settings_path() == tmp_path / "xdg-c" / "kudos" / "settings.json"
    assert paths.get_chats_dir() == tmp_path / "xdg-d" / "kudos" / "chats"
    assert paths.get_prompts_dir() == tmp_path / "xdg-d" / "kudos" / "prompts"
    assert paths.get_templates_path() == tmp_path / "xdg-d" / "kudos" / "templates.json"
    assert paths.templates_path() == paths.get_templates_path()


def test_linux_xdg_fallback_without_env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths.sys, "platform", "linux")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert paths.get_config_dir() == tmp_path / "home" / ".config" / "kudos"
    assert paths.get_data_dir() == tmp_path / "home" / ".local" / "share" / "kudos"


def test_env_overrides_win(tmp_path, monkeypatch):
    monkeypatch.setenv("KUDOS_CONFIG_DIR", str(tmp_path / "custom-config"))
    monkeypatch.setenv("KUDOS_DATA_DIR", str(tmp_path / "custom-data"))
    assert paths.get_config_dir() == tmp_path / "custom-config"
    assert paths.get_data_dir() == tmp_path / "custom-data"


def test_macos_and_windows_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(paths.sys, "platform", "darwin")
    expected = tmp_path / "home" / "Library" / "Application Support" / "KUDOS"
    assert paths.get_config_dir() == expected
    assert paths.get_data_dir() == expected

    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    assert paths.get_config_dir() == tmp_path / "appdata" / "KUDOS"
    assert paths.get_data_dir() == tmp_path / "localappdata" / "KUDOS"


def test_settings_default_path_uses_user_config_dir_and_private_permissions(
    tmp_path, monkeypatch
):
    config = tmp_path / "config"
    monkeypatch.setenv("KUDOS_CONFIG_DIR", str(config))
    save_settings(Settings(model="saved-model"))
    settings_file = config / "settings.json"
    assert settings_file.exists()
    assert load_settings().model == "saved-model"
    if os.name == "posix":
        assert stat.S_IMODE(settings_file.stat().st_mode) == 0o600


def test_prompts_and_chats_default_to_user_data_dir(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("KUDOS_DATA_DIR", str(data))
    save_prompt("Tea Expert", "You are a tea expert.")
    assert [prompt.name for prompt in list_prompts()] == ["Tea Expert"]
    assert (data / "prompts" / "Tea Expert.md").exists()

    storage = ChatStorage()
    chat = ChatSession(title="Saved", system_prompt="Hi", messages=[Message("user", "Yo")])
    path = storage.save(chat)
    assert path.parent == data / "chats"
    assert storage.load(chat.chat_id).title == "Saved"


def test_migration_copies_legacy_files_without_deleting(tmp_path):
    legacy = tmp_path / "legacy"
    (legacy / "saved chats").mkdir(parents=True)
    (legacy / "prompts").mkdir(parents=True)
    (legacy / "settings.json").write_text(
        json.dumps({"model": "legacy-model"}), encoding="utf-8"
    )
    (legacy / "saved chats" / "Old chat.json").write_text(
        json.dumps(
            {
                "title": "Old chat",
                "system_prompt": "You are old.",
                "chat_id": "old1",
                "messages": [{"role": "user", "content": "Hi"}],
            }
        ),
        encoding="utf-8",
    )
    (legacy / "prompts" / "Old prompt.md").write_text("Old prompt.", encoding="utf-8")

    config = tmp_path / "new-config"
    data = tmp_path / "new-data"
    migrated = paths.migrate_legacy_data(
        project_root=legacy, config_dir=config, data_dir=data
    )
    assert len(migrated) == 3
    assert (config / "settings.json").exists()
    assert (data / "chats" / "Old chat.json").exists()
    assert (data / "prompts" / "Old prompt.md").exists()
    # Legacy files are kept as a safety copy.
    assert (legacy / "settings.json").exists()
    assert (legacy / "saved chats" / "Old chat.json").exists()
    assert (legacy / "prompts" / "Old prompt.md").exists()
    if os.name == "posix":
        assert stat.S_IMODE((config / "settings.json").stat().st_mode) == 0o600

    # Existing new data is never overwritten by a second migration.
    (config / "settings.json").write_text(
        json.dumps({"model": "new-model"}), encoding="utf-8"
    )
    paths.migrate_legacy_data(project_root=legacy, config_dir=config, data_dir=data)
    assert json.loads((config / "settings.json").read_text())["model"] == "new-model"


async def test_app_startup_migrates_legacy_and_lists_saved_chat(tmp_path, monkeypatch):
    from kudos.ui.app import KudosApp

    legacy = tmp_path / "legacy-root"
    (legacy / "saved chats").mkdir(parents=True)
    (legacy / "settings.json").write_text(
        json.dumps({"model": "migrated-model", "theme": "kudos"}), encoding="utf-8"
    )
    (legacy / "saved chats" / "Migrated.json").write_text(
        json.dumps(
            {
                "title": "Migrated",
                "system_prompt": "Hi",
                "chat_id": "migrated1",
                "messages": [{"role": "user", "content": "Hello"}],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(paths, "PROJECT_ROOT", legacy)
    monkeypatch.setenv("KUDOS_CONFIG_DIR", str(tmp_path / "app-config"))
    monkeypatch.setenv("KUDOS_DATA_DIR", str(tmp_path / "app-data"))

    app = KudosApp()
    assert app.settings.model == "migrated-model"
    assert app.storage.directory == tmp_path / "app-data" / "chats"
    async with app.run_test() as pilot:
        await pilot.pause()
        assert len(app.storage.list_chats()) == 1
        assert app.storage.list_chats()[0].title == "Migrated"


def test_app_startup_migrates_legacy_prompts_and_scene_to_templates(
    tmp_path, monkeypatch
):
    from kudos.core.templates import list_user_templates, template_by_name
    from kudos.ui.app import KudosApp

    legacy = tmp_path / "legacy-root"
    (legacy / "prompts").mkdir(parents=True)
    (legacy / "prompts" / "Tea Expert.md").write_text(
        "You are a tea expert.", encoding="utf-8"
    )
    legacy_settings = {
        "model": "migrated-model",
        "default_prompt": "custom",
        "default_prompt_text": "Be concise.",
        "mode": "scene",
        "scene_prompt": "A rooftop party in the rain.",
        "scene_personas": [
            {"name": "Maya", "description": "A sharp-tongued journalist."}
        ],
    }
    (legacy / "settings.json").write_text(
        json.dumps(legacy_settings), encoding="utf-8"
    )
    monkeypatch.setattr(paths, "PROJECT_ROOT", legacy)
    config = tmp_path / "app-config"
    data = tmp_path / "app-data"
    monkeypatch.setenv("KUDOS_CONFIG_DIR", str(config))
    monkeypatch.setenv("KUDOS_DATA_DIR", str(data))

    app = KudosApp()
    assert app.settings.model == "migrated-model"
    assert app.settings.default_template == "Default scene"
    templates_file = data / "templates.json"
    assert templates_file.exists()
    assert [t.name for t in list_user_templates(templates_file)] == [
        "Default scene",
        "Tea Expert",
    ]
    scene = template_by_name("Default scene", templates_file)
    assert scene is not None
    assert scene.mode == "scene"
    assert scene.prompt == "A rooftop party in the rain."
    assert scene.personas[0].name == "Maya"
    tea = template_by_name("Tea Expert", templates_file)
    assert tea is not None and tea.prompt == "You are a tea expert."
    # Favorite default is persisted in the new schema; legacy files stay put.
    saved_settings = json.loads((config / "settings.json").read_text(encoding="utf-8"))
    assert saved_settings["default_template"] == "Default scene"
    assert "scene_prompt" not in saved_settings
    assert json.loads((legacy / "settings.json").read_text(encoding="utf-8")) == (
        legacy_settings
    )
    assert (legacy / "prompts" / "Tea Expert.md").read_text(encoding="utf-8") == (
        "You are a tea expert."
    )
