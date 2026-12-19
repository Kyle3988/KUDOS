import json

from kudos.config import (
    CUSTOM_PROMPT,
    DEFAULT_ENDPOINT,
    DEFAULT_MODEL,
    DEFAULT_PROMPT,
    ScenePersona,
    Settings,
    load_settings,
    save_settings,
)
from kudos.core.session import MODE_CHAT, MODE_SCENE


def test_defaults():
    settings = Settings()
    assert settings.endpoint == DEFAULT_ENDPOINT
    assert settings.model == DEFAULT_MODEL
    assert settings.api_key == ""
    assert settings.default_prompt == DEFAULT_PROMPT
    assert settings.default_prompt == "Kudos default"
    assert settings.default_prompt_text == ""
    assert settings.theme == "kudos"
    assert settings.message_threshold == 35
    assert settings.compaction_window == 6
    assert settings.mode == MODE_CHAT
    assert settings.scene_prompt == ""
    assert settings.scene_personas == []


def test_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(
        endpoint="http://example:1234/v1/",
        theme="dracula",
        model="qwen3:8b",
        api_key="secret",
        default_prompt=CUSTOM_PROMPT,
        default_prompt_text="You are a test.",
        message_threshold=20,
        compaction_window=4,
        mode=MODE_SCENE,
        scene_prompt="A rainy rooftop.",
        scene_personas=[
            ScenePersona("Maya", "A sharp-tongued journalist."),
            ScenePersona("Kevin", ""),
        ],
    )
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded == settings
    assert path.read_text(encoding="utf-8")  # file exists and is readable
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["mode"] == MODE_SCENE
    assert data["scene_personas"][0]["name"] == "Maya"


def test_scene_fields_default_when_absent():
    """Older settings files load with defaults for newer fields."""
    settings = Settings.from_dict(
        {"endpoint": "http://x/v1", "model": "llama3", "default_prompt": "Kudos default"}
    )
    assert settings.theme == "kudos"
    assert settings.mode == MODE_CHAT
    assert settings.scene_prompt == ""
    assert settings.scene_personas == []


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


def test_invalid_scene_mode_falls_back_to_chat():
    settings = Settings.from_dict({"mode": "something-else"})
    assert settings.mode == MODE_CHAT


def test_malformed_scene_personas_are_skipped():
    settings = Settings.from_dict(
        {
            "mode": MODE_SCENE,
            "scene_personas": [
                {"name": "Maya", "description": "A journalist."},
                {"name": "  ", "description": "No name."},
                {"description": "Also no name."},
                "not a dict",
                None,
                {"name": "Kevin"},
            ],
        }
    )
    assert settings.mode == MODE_SCENE
    assert settings.scene_personas == [
        ScenePersona("Maya", "A journalist."),
        ScenePersona("Kevin", ""),
    ]


def test_non_list_scene_personas_falls_back_to_empty():
    settings = Settings.from_dict({"scene_personas": "corrupt"})
    assert settings.scene_personas == []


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


def test_legacy_system_prompt_migrates_to_custom_text():
    """v0.1.x persisted free text in system_prompt; migrate it once."""
    settings = Settings.from_dict(
        {"system_prompt": "Old default.", "endpoint": "http://x/v1"}
    )
    assert settings.default_prompt == CUSTOM_PROMPT
    assert settings.default_prompt_text == "Old default."
    assert settings.endpoint == "http://x/v1"


def test_empty_legacy_system_prompt_falls_back_to_kudos_default():
    settings = Settings.from_dict({"system_prompt": "", "model": "llama3"})
    assert settings.default_prompt == DEFAULT_PROMPT
    assert settings.default_prompt_text == ""
    assert settings.model == "llama3"


def test_explicit_default_prompt_wins_over_legacy_field():
    settings = Settings.from_dict(
        {"default_prompt": "Potato Consultant", "system_prompt": "Ignored."}
    )
    assert settings.default_prompt == "Potato Consultant"
    assert settings.default_prompt_text == ""


def test_normalized_endpoint_strips_trailing_slash():
    settings = Settings(endpoint="http://localhost:11434/v1/")
    assert settings.normalized_endpoint() == "http://localhost:11434/v1"


def test_saved_file_is_plain_json(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["endpoint"] == DEFAULT_ENDPOINT