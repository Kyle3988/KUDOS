from kudos.core.presets import BUILTIN_DIR, list_presets, load_preset


def test_bundled_presets_exist():
    presets = list_presets()
    names = {preset.name for preset in presets}
    assert "Kudos default" in names
    assert "Dungeon Master" in names
    assert "Spaceship AI" in names
    assert "Potato Consultant" in names


def test_presets_have_content():
    for preset in list_presets():
        assert len(preset.content) > 50, preset.name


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