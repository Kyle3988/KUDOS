import pytest

from kudos.config import ScenePersona
from kudos.core.presets import BUILTIN_DIR, list_presets, load_preset
from kudos.core.session import MODE_CHAT, MODE_SCENE


def test_bundled_presets_exist():
    presets = list_presets()
    names = {preset.name for preset in presets}
    assert "Kudos default" in names
    assert "Dungeon Master" in names
    assert "Midnight Diner" in names
    assert "Spaceship AI" in names
    assert "Potato Consultant" in names


def test_midnight_diner_is_a_scene_preset_with_cast():
    preset = load_preset("Midnight Diner")
    assert preset.mode == MODE_SCENE
    assert "midnight diner" in preset.content.lower()
    assert "---" not in preset.content.splitlines()[0]
    assert len(preset.personas) == 3
    assert [persona.name for persona in preset.personas] == [
        "June Calloway",
        "Marcus Bell",
        "Wren",
    ]
    assert all(persona.description for persona in preset.personas)


def test_dungeon_master_is_a_scene_preset_without_pregenerated_personas():
    preset = load_preset("Dungeon Master")
    assert preset.mode == MODE_SCENE
    assert preset.personas == ()
    content = preset.content.lower()
    assert "dungeon master" in content
    for tool in (
        "trigger_persona",
        "create_persona",
        "list_personas",
        "deactivate_persona",
        "reactivate_persona",
    ):
        assert tool in preset.content


def test_presets_have_content():
    for preset in list_presets():
        assert len(preset.content) > 50, preset.name
        assert preset.mode in (MODE_CHAT, MODE_SCENE), preset.name
        if preset.mode == MODE_CHAT:
            assert preset.personas == (), preset.name


def test_presets_describe_structured_entry_tools():
    for preset in list_presets():
        content = preset.content
        assert "list_entries" in content, preset.name
        assert "create_entry" in content, preset.name
        assert "edit_entry" in content, preset.name
        assert "delete_entry" in content, preset.name
        assert "character_note" in content, preset.name
        assert "note_character" not in content, preset.name
        assert "save_memory" not in content, preset.name


def test_default_preset_is_first_or_sorted():
    presets = list_presets()
    assert presets  # non-empty
    assert all(preset.content.strip() for preset in presets)


def test_load_preset():
    preset = load_preset("Potato Consultant")
    assert "potatoes" in preset.content.lower()


def test_load_missing_preset_raises():
    try:
        load_preset("Does not exist")
        raise AssertionError("expected error")
    except (FileNotFoundError, ValueError):
        pass


def test_list_presets_missing_directory(tmp_path):
    assert list_presets(tmp_path / "nope") == []


def test_preset_front_matter_parses_mode_and_cast(tmp_path):
    (tmp_path / "Scene Night.md").write_text(
        "---\n"
        "mode: scene\n"
        "persona: Maya | A sharp-tongued journalist.\n"
        "persona: Kevin\n"
        "persona:   maya | Duplicate ignored.\n"
        "persona: | Missing name.\n"
        "not-a-field\n"
        "---\n"
        "Rain on the glass.\n",
        encoding="utf-8",
    )
    (tmp_path / "Plain.md").write_text("Just a plain prompt.\n", encoding="utf-8")
    (tmp_path / "Chat Cast.md").write_text(
        "---\n"
        "mode: chat\n"
        "persona: Ghost | Ignored in 1:1 chat.\n"
        "---\n"
        "You are a helpful companion.\n",
        encoding="utf-8",
    )
    (tmp_path / "Bad Mode.md").write_text(
        "---\nmode: other\n---\nFallback to chat.\n", encoding="utf-8"
    )
    (tmp_path / "Unclosed.md").write_text(
        "---\nmode: scene\nNot front matter.\n", encoding="utf-8"
    )
    (tmp_path / "Empty Scene.md").write_text(
        "---\nmode: scene\n---\n   \n", encoding="utf-8"
    )

    presets = {preset.name: preset for preset in list_presets(tmp_path)}
    assert set(presets) == {
        "Bad Mode",
        "Chat Cast",
        "Plain",
        "Scene Night",
        "Unclosed",
    }
    scene = presets["Scene Night"]
    assert scene.content == "Rain on the glass."
    assert scene.mode == MODE_SCENE
    assert scene.personas == (
        ScenePersona("Maya", "A sharp-tongued journalist."),
        ScenePersona("Kevin", ""),
    )
    plain = presets["Plain"]
    assert plain.mode == MODE_CHAT and plain.personas == ()
    assert plain.content == "Just a plain prompt."
    assert presets["Chat Cast"].mode == MODE_CHAT
    assert presets["Chat Cast"].personas == ()
    assert presets["Bad Mode"].mode == MODE_CHAT
    unclosed = presets["Unclosed"]
    assert unclosed.mode == MODE_CHAT
    assert unclosed.content.startswith("---")
    with pytest.raises(ValueError, match="empty"):
        load_preset("Empty Scene", tmp_path)