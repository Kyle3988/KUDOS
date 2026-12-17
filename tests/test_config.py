import json

from kudos.config import DEFAULT_ENDPOINT, DEFAULT_MODEL, Settings, load_settings, save_settings


def test_defaults():
    settings = Settings()
    assert settings.endpoint == DEFAULT_ENDPOINT
    assert settings.model == DEFAULT_MODEL
    assert settings.api_key == ""
    assert settings.system_prompt == ""


def test_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(
        endpoint="http://example:1234/v1/",
        model="qwen3:8b",
        api_key="secret",
        system_prompt="You are a test.",
    )
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded == settings
    assert path.read_text(encoding="utf-8")  # file exists and is readable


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


def test_normalized_endpoint_strips_trailing_slash():
    settings = Settings(endpoint="http://localhost:11434/v1/")
    assert settings.normalized_endpoint() == "http://localhost:11434/v1"


def test_saved_file_is_plain_json(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["endpoint"] == DEFAULT_ENDPOINT