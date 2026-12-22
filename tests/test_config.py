import json

from kudos.config import (
    CUSTOM_PROMPT,
    DEFAULT_ENDPOINT,
    DEFAULT_MODEL,
    DEFAULT_PROMPT,
    DEFAULT_TEMPLATE,
    Settings,
    load_settings,
    save_settings,
)


def test_defaults():
    settings = Settings()
    assert settings.endpoint == DEFAULT_ENDPOINT
    assert settings.model == DEFAULT_MODEL
    assert settings.api_key == ""
    assert settings.default_template == DEFAULT_TEMPLATE
    assert settings.default_template == "Kudos default"
    assert settings.theme == "kudos"
    assert settings.message_threshold == 35
    assert settings.compaction_window == 6
    assert settings.auto_continue is False
    assert settings.auto_continue_delay == 30.0


def test_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(
        endpoint="http://example:1234/v1/",
        theme="dracula",
        model="qwen3:8b",
        api_key="secret",
        default_template="Rainy Rooftop",
        message_threshold=20,
        compaction_window=4,
        auto_continue=True,
        auto_continue_delay=12.5,
    )
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded == settings
    assert path.read_text(encoding="utf-8")  # file exists and is readable
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["default_template"] == "Rainy Rooftop"
    assert "scene_prompt" not in data
    assert "scene_personas" not in data


def test_newer_fields_default_when_absent():
    """Older settings files load with defaults for newer fields."""
    settings = Settings.from_dict(
        {"endpoint": "http://x/v1", "model": "llama3", "default_prompt": "Kudos default"}
    )
    assert settings.theme == "kudos"
    assert settings.default_template == "Kudos default"
    assert settings.message_threshold == 35
    assert settings.compaction_window == 6
    assert settings.auto_continue is False
    assert settings.auto_continue_delay == 30.0


def test_legacy_default_prompt_name_maps_to_default_template():
    assert Settings.from_dict({"default_prompt": "Dungeon Master"}).default_template == (
        "Dungeon Master"
    )
    assert Settings.from_dict({"default_prompt": "Potato Consultant"}).default_template == (
        "Potato Consultant"
    )


def test_legacy_custom_prompt_falls_back_until_migration():
    for data in (
        {"default_prompt": CUSTOM_PROMPT, "default_prompt_text": "Old default."},
        {"system_prompt": "Old default."},
    ):
        settings = Settings.from_dict(data)
        assert settings.default_template == DEFAULT_TEMPLATE
        assert not hasattr(settings, "default_prompt_text")


def test_explicit_default_template_wins_over_legacy_field():
    settings = Settings.from_dict(
        {
            "default_template": "New Scene",
            "default_prompt": "Dungeon Master",
            "system_prompt": "Ignored.",
        }
    )
    assert settings.default_template == "New Scene"


def test_legacy_scene_fields_are_ignored_by_settings_parser():
    settings = Settings.from_dict(
        {
            "mode": "scene",
            "scene_prompt": "A rainy rooftop.",
            "scene_personas": [{"name": "Maya", "description": "A journalist."}],
        }
    )
    assert settings.default_template == DEFAULT_TEMPLATE
    assert not hasattr(settings, "mode")
    assert not hasattr(settings, "scene_personas")


def test_invalid_or_blank_theme_falls_back_to_kudos():
    assert Settings.from_dict({"theme": "   "}).theme == "kudos"
    assert Settings.from_dict({"theme": 123}).theme == "123"


def test_compaction_settings_defaults_and_validation():
    settings = Settings.from_dict({})
    assert settings.message_threshold == 35
    assert settings.compaction_window == 6
    assert Settings.from_dict({"message_threshold": 0}).message_threshold == 0
    assert Settings.from_dict({"message_threshold": -3}).message_threshold == 35
    assert Settings.from_dict({"message_threshold": "abc"}).message_threshold == 35
    assert Settings.from_dict({"compaction_window": 0}).compaction_window == 6
    assert Settings.from_dict({"compaction_window": -2}).compaction_window == 6
    assert Settings.from_dict({"compaction_window": "bad"}).compaction_window == 6
    valid = Settings.from_dict({"message_threshold": "12", "compaction_window": "3"})
    assert (valid.message_threshold, valid.compaction_window) == (12, 3)


def test_auto_continue_settings_validation():
    valid = Settings.from_dict({"auto_continue": "true", "auto_continue_delay": "7.5"})
    assert valid.auto_continue is True
    assert valid.auto_continue_delay == 7.5
    assert Settings.from_dict({"auto_continue": "false"}).auto_continue is False
    assert Settings.from_dict({"auto_continue": "yes"}).auto_continue is True
    assert Settings.from_dict({"auto_continue": 1}).auto_continue is False
    for value in (0, -5, "abc", None, True, "inf"):
        assert Settings.from_dict({"auto_continue_delay": value}).auto_continue_delay == 30.0


def test_missing_file_falls_back_to_defaults(tmp_path):
    loaded = load_settings(tmp_path / "nope.json")
    assert loaded.endpoint == DEFAULT_ENDPOINT


def test_corrupt_file_falls_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.endpoint == DEFAULT_ENDPOINT


def test_non_dict_json_falls_back(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    loaded = load_settings(path)
    assert loaded.model == DEFAULT_MODEL


def test_partial_dict_uses_defaults():
    settings = Settings.from_dict({"model": "llama3.1:8b"})
    assert settings.model == "llama3.1:8b"
    assert settings.endpoint == DEFAULT_ENDPOINT


def test_default_template_csv_trailing_whitespace_trimmed():
    assert Settings.from_dict({"default_template": "  Praise  "}).default_template == "Praise"


def test_normalized_endpoint_strips_trailing_slash():
    settings = Settings(endpoint="http://localhost:11434/v1/")
    assert settings.normalized_endpoint() == "http://localhost:11434/v1"


def test_saved_file_is_plain_json(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["endpoint"] == DEFAULT_ENDPOINT
