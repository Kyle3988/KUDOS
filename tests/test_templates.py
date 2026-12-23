"""Tests for named chat templates and legacy template migration."""

from __future__ import annotations

import json
import stat

import pytest

from kudos.config import DEFAULT_TEMPLATE, ScenePersona, Settings
from kudos.core.prompts import save_prompt
from kudos.core.session import MODE_CHAT, MODE_SCENE
from kudos.core.templates import (
    ChatTemplate,
    builtin_templates,
    delete_template,
    is_bundled_name,
    list_templates,
    list_user_templates,
    migrate_legacy_templates,
    save_template,
    suggested_copy_name,
    template_by_name,
)


def test_bundled_templates_are_read_only_templates():
    bundled = builtin_templates()
    assert [template.name for template in bundled] == [
        "Dungeon Master",
        "Kudos default",
        "Midnight Diner",
        "Potato Consultant",
        "Spaceship AI",
    ]
    assert all(template.builtin for template in bundled)
    assert {template.name: template.mode for template in bundled} == {
        "Dungeon Master": MODE_SCENE,
        "Kudos default": MODE_CHAT,
        "Midnight Diner": MODE_SCENE,
        "Potato Consultant": MODE_CHAT,
        "Spaceship AI": MODE_CHAT,
    }
    assert all(template.prompt for template in bundled)
    kudos = template_by_name("Kudos default")
    assert kudos is not None and kudos.builtin
    assert "Your name is Kudos" in kudos.prompt
    diner = template_by_name("Midnight Diner")
    assert diner is not None and diner.builtin
    assert [persona.name for persona in diner.personas] == [
        "June Calloway",
        "Marcus Bell",
        "Wren",
    ]
    assert all(persona.description for persona in diner.personas)
    assert is_bundled_name("Kudos default")
    assert is_bundled_name("  kudos   DEFAULT  ")
    assert is_bundled_name("Midnight Diner")
    assert not is_bundled_name("My Scene")


def test_save_list_and_roundtrip_scene_template(tmp_path):
    path = tmp_path / "templates.json"
    scene = ChatTemplate(
        name="  Rainy Rooftop  ",
        mode=MODE_SCENE,
        prompt="  A rooftop party in the rain.  ",
        personas=[
            ScenePersona("Maya", "A sharp-tongued journalist."),
            ScenePersona("Kevin", ""),
        ],
    )
    saved = save_template(scene, path=path)
    assert saved == ChatTemplate(
        name="Rainy Rooftop",
        mode=MODE_SCENE,
        prompt="A rooftop party in the rain.",
        personas=[
            ScenePersona("Maya", "A sharp-tongued journalist."),
            ScenePersona("Kevin", ""),
        ],
    )
    assert saved.builtin is False
    assert list_user_templates(path) == [saved]
    all_names = [template.name for template in list_templates(path)]
    assert all_names[:5] == [
        "Dungeon Master",
        "Kudos default",
        "Midnight Diner",
        "Potato Consultant",
        "Spaceship AI",
    ]
    assert all_names[5:] == ["Rainy Rooftop"]
    loaded = template_by_name("Rainy Rooftop", path)
    assert loaded == saved
    assert not loaded.builtin
    # Atomic write leaves no temp file and stores a defensive JSON object.
    assert list(tmp_path.glob("*.tmp")) == []
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["templates"][0]["name"] == "Rainy Rooftop"
    assert data["templates"][0]["mode"] == MODE_SCENE
    assert data["templates"][0]["personas"][0]["name"] == "Maya"
    if stat.S_IMODE(path.stat().st_mode) and hasattr(stat, "S_IMODE"):
        # Private permissions are best-effort, like other user data files.
        assert path.exists()


def test_opening_fields_roundtrip_and_defaults(tmp_path):
    """v2.2.0: ai_opens/opening_prompt default to off/empty and round-trip
    through templates.json (the opening text is stripped on save)."""
    path = tmp_path / "templates.json"
    plain = save_template(ChatTemplate(name="Plain", prompt="Hi."), path=path)
    assert plain.ai_opens is False
    assert plain.opening_prompt == ""

    opener = save_template(
        ChatTemplate(
            name="Opener",
            mode=MODE_SCENE,
            prompt="  A rainy rooftop.  ",
            ai_opens=True,
            opening_prompt="  The rain begins.  ",
        ),
        path=path,
    )
    assert opener.ai_opens is True
    assert opener.opening_prompt == "The rain begins."
    assert opener.prompt == "A rainy rooftop."
    loaded = template_by_name("Opener", path)
    assert loaded == opener
    data = json.loads(path.read_text(encoding="utf-8"))
    entry = next(t for t in data["templates"] if t["name"] == "Opener")
    assert entry["ai_opens"] is True
    assert entry["opening_prompt"] == "The rain begins."
    # Bundled presets keep the feature off.
    assert all(
        not template.ai_opens and not template.opening_prompt
        for template in builtin_templates()
    )


def test_templates_without_opening_keys_load_with_feature_off(tmp_path):
    """v2.2.0: pre-opening templates.json files (and malformed opening
    values) parse defensively - the feature simply stays off."""
    path = tmp_path / "templates.json"
    path.write_text(
        json.dumps(
            {
                "templates": [
                    {"name": "Old", "mode": "chat", "prompt": "Hi.", "personas": []},
                    {
                        "name": "Weird",
                        "mode": "chat",
                        "prompt": "Hi.",
                        "ai_opens": "not a boolean",
                        "opening_prompt": None,
                    },
                    {
                        "name": "Truthy",
                        "mode": "chat",
                        "prompt": "Hi.",
                        "ai_opens": "yes",
                        "opening_prompt": "  Hello there.  ",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    loaded = {t.name: t for t in list_user_templates(path)}
    assert loaded["Old"].ai_opens is False
    assert loaded["Old"].opening_prompt == ""
    assert loaded["Weird"].ai_opens is False  # unrecognized value -> default
    assert loaded["Weird"].opening_prompt == ""
    assert loaded["Truthy"].ai_opens is True
    assert loaded["Truthy"].opening_prompt == "Hello there."


def test_scene_template_may_have_empty_prompt(tmp_path):
    path = tmp_path / "templates.json"
    saved = save_template(
        ChatTemplate(name="Empty Stage", mode=MODE_SCENE, prompt="   "),
        path=path,
    )
    assert saved.prompt == ""
    assert template_by_name("Empty Stage", path) == saved


def test_chat_template_requires_prompt(tmp_path):
    with pytest.raises(ValueError, match="System prompt must not be empty"):
        save_template(
            ChatTemplate(name="No Prompt", mode=MODE_CHAT, prompt="   "),
            path=tmp_path / "templates.json",
        )
    assert list_user_templates(tmp_path / "templates.json") == []


def test_empty_or_bundled_name_is_rejected(tmp_path):
    path = tmp_path / "templates.json"
    with pytest.raises(ValueError, match="name must not be empty"):
        save_template(ChatTemplate(name="  ", prompt="Hi"), path=path)
    with pytest.raises(ValueError, match="bundled preset"):
        save_template(
            ChatTemplate(name="Kudos default", prompt="Replacement"),
            path=path,
        )
    assert list_user_templates(path) == []


def test_invalid_mode_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="Conversation mode"):
        save_template(
            ChatTemplate(name="Bad", mode="other", prompt="Hi"),
            path=tmp_path / "templates.json",
        )


def test_save_update_and_rename(tmp_path):
    path = tmp_path / "templates.json"
    save_template(ChatTemplate(name="Tea", prompt="You like tea."), path=path)
    save_template(ChatTemplate(name="Coffee", prompt="You like coffee."), path=path)
    # Update in place by original name.
    updated = save_template(
        ChatTemplate(name="Tea", prompt="You love tea."), original_name="Tea", path=path
    )
    assert updated.name == "Tea"
    assert template_by_name("Tea", path).prompt == "You love tea."
    # Rename keeps one entry and checks collisions at the new name.
    renamed = save_template(
        ChatTemplate(name="Chai", prompt="You love chai."), original_name="Tea", path=path
    )
    assert renamed.name == "Chai"
    assert template_by_name("Tea", path) is None
    assert [t.name for t in list_user_templates(path)] == ["Chai", "Coffee"]
    with pytest.raises(ValueError, match="already exists"):
        save_template(
            ChatTemplate(name="Coffee", prompt="Conflict."), original_name="Chai", path=path
        )
    with pytest.raises(ValueError, match="already exists"):
        save_template(ChatTemplate(name="Coffee", prompt="Conflict."), path=path)
    # Case-insensitive duplicate names are rejected too.
    with pytest.raises(ValueError, match="already exists"):
        save_template(ChatTemplate(name="chai", prompt="Other."), path=path)


def test_duplicate_persona_names_are_deduped(tmp_path):
    path = tmp_path / "templates.json"
    saved = save_template(
        ChatTemplate(
            name="Crowd",
            mode=MODE_SCENE,
            prompt="",
            personas=[
                ScenePersona("Maya", "First."),
                ScenePersona("  maya ", "Second."),
                ScenePersona("  ", "No name."),
            ],
        ),
        path=path,
    )
    assert saved.personas == [ScenePersona("Maya", "First.")]


def test_delete_template_rules(tmp_path):
    path = tmp_path / "templates.json"
    save_template(ChatTemplate(name="Tea", prompt="You like tea."), path=path)
    assert delete_template("Kudos default", path=path) is False
    assert delete_template("Missing", path=path) is False
    assert delete_template("Tea", path=path) is True
    assert list_user_templates(path) == []
    assert delete_template("Tea", path=path) is False


def test_malformed_template_file_is_skipped_defensively(tmp_path):
    path = tmp_path / "templates.json"
    path.write_text("{not json", encoding="utf-8")
    assert list_user_templates(path) == []
    assert [t.name for t in list_templates(path)] == [
        "Dungeon Master",
        "Kudos default",
        "Midnight Diner",
        "Potato Consultant",
        "Spaceship AI",
    ]
    path.write_text(json.dumps({"templates": "not a list"}), encoding="utf-8")
    assert list_user_templates(path) == []
    path.write_text(
        json.dumps(
            {
                "templates": [
                    {
                        "name": "Good",
                        "mode": "scene",
                        "prompt": "Prompt.",
                        "personas": [
                            {"name": "Maya", "description": "A journalist."},
                            {"name": "   "},
                            "bad",
                            None,
                        ],
                    },
                    {"name": "Bad Mode", "mode": "weird", "prompt": "Hi"},
                    {"name": "   ", "prompt": "No name"},
                    "not a dict",
                    {"name": "Kudos default", "prompt": "Shadow attempt"},
                    {"name": "good", "prompt": "Duplicate"},
                ]
            }
        ),
        encoding="utf-8",
    )
    loaded = list_user_templates(path)
    assert [t.name for t in loaded] == ["Bad Mode", "Good"]
    assert loaded[0].mode == MODE_CHAT
    assert loaded[1].mode == MODE_SCENE
    assert loaded[1].personas == [ScenePersona("Maya", "A journalist.")]
    # A bare JSON list is accepted for forward compatibility.
    path.write_text(
        json.dumps([{"name": "Bare", "mode": "chat", "prompt": "Hi"}]),
        encoding="utf-8",
    )
    assert [t.name for t in list_user_templates(path)] == ["Bare"]


def test_suggested_copy_name_avoids_collisions(tmp_path):
    path = tmp_path / "templates.json"
    assert suggested_copy_name("Kudos default", path) == "Kudos default copy"
    save_template(ChatTemplate(name="Kudos default copy", prompt="A."), path=path)
    assert suggested_copy_name("Kudos default", path) == "Kudos default copy 2"
    assert suggested_copy_name("Kudos default copy 2", path) == (
        "Kudos default copy 2 copy"
    )


def test_migrate_imports_saved_prompts_and_keeps_legacy_files(tmp_path):
    templates = tmp_path / "templates.json"
    prompts = tmp_path / "prompts"
    settings_path = tmp_path / "settings.json"
    save_prompt("Dungeon master scene", "Run a dungeon.", directory=prompts)
    # A saved prompt shadowed by a bundled preset is skipped, not duplicated.
    save_prompt("Kudos default", "Shadowed content.", directory=prompts)
    settings_path.write_text(
        json.dumps(
            {
                "model": "legacy-model",
                "default_prompt": "Dungeon master scene",
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(model="legacy-model", default_template="Dungeon master scene")

    migrated = migrate_legacy_templates(
        settings,
        settings_path=settings_path,
        prompts_dir=prompts,
        templates_path=templates,
    )
    assert migrated.default_template == "Dungeon master scene"
    assert templates.exists()
    user = list_user_templates(templates)
    assert [(t.name, t.mode, t.prompt) for t in user] == [
        ("Dungeon master scene", MODE_CHAT, "Run a dungeon.")
    ]
    # Legacy prompt files remain untouched.
    assert (prompts / "Dungeon master scene.md").exists()
    # Second call is a no-op because the templates file now exists.
    save_template(ChatTemplate(name="New", prompt="New."), path=templates)
    again = migrate_legacy_templates(
        Settings(),
        settings_path=settings_path,
        prompts_dir=prompts,
        templates_path=templates,
    )
    assert again == Settings()
    assert [t.name for t in list_user_templates(templates)] == [
        "Dungeon master scene",
        "New",
    ]


def test_migrate_legacy_scene_settings_into_template(tmp_path):
    templates = tmp_path / "templates.json"
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "model": "legacy-model",
                "default_prompt": "Kudos default",
                "mode": "scene",
                "scene_prompt": "A rooftop party in the rain.",
                "scene_personas": [
                    {"name": "Maya", "description": "A sharp-tongued journalist."},
                    {"name": "  "},
                    "bad",
                ],
            }
        ),
        encoding="utf-8",
    )
    settings = Settings(model="legacy-model", default_template="Kudos default")
    migrated = migrate_legacy_templates(
        settings,
        settings_path=settings_path,
        prompts_dir=tmp_path / "no-prompts",
        templates_path=templates,
    )
    assert migrated.default_template == "Default scene"
    assert migrated.model == "legacy-model"
    scene = template_by_name("Default scene", templates)
    assert scene is not None
    assert scene.mode == MODE_SCENE
    assert scene.prompt == "A rooftop party in the rain."
    assert scene.personas == [ScenePersona("Maya", "A sharp-tongued journalist.")]


def test_migrate_legacy_scene_mode_with_no_prompt_or_cast(tmp_path):
    templates = tmp_path / "templates.json"
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"mode": "scene", "default_prompt": "Kudos default"}),
        encoding="utf-8",
    )
    migrated = migrate_legacy_templates(
        Settings(),
        settings_path=settings_path,
        prompts_dir=tmp_path / "no-prompts",
        templates_path=templates,
    )
    assert migrated.default_template == "Default scene"
    scene = template_by_name("Default scene", templates)
    assert scene is not None
    assert scene.mode == MODE_SCENE and scene.prompt == "" and scene.personas == []


def test_migrate_chat_mode_scene_prompt_into_chat_template(tmp_path):
    templates = tmp_path / "templates.json"
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "mode": "chat",
                "scene_prompt": "Saved companion prompt.",
                "scene_personas": [{"name": "Maya"}],
            }
        ),
        encoding="utf-8",
    )
    migrated = migrate_legacy_templates(
        Settings(),
        settings_path=settings_path,
        prompts_dir=tmp_path / "no-prompts",
        templates_path=templates,
    )
    assert migrated.default_template == "Default prompt"
    template = template_by_name("Default prompt", templates)
    assert template is not None
    assert template.mode == MODE_CHAT
    assert template.prompt == "Saved companion prompt."
    assert template.personas == [ScenePersona("Maya", "")]


def test_migrate_legacy_custom_and_system_prompts(tmp_path):
    for raw, expected_text in (
        (
            {"default_prompt": "custom", "default_prompt_text": "Custom text."},
            "Custom text.",
        ),
        ({"system_prompt": "Old free text."}, "Old free text."),
    ):
        folder = tmp_path / str(abs(hash(expected_text)))
        settings_path = folder / "settings.json"
        folder.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(raw), encoding="utf-8")
        templates = folder / "templates.json"
        migrated = migrate_legacy_templates(
            Settings(),
            settings_path=settings_path,
            prompts_dir=folder / "no-prompts",
            templates_path=templates,
        )
        assert migrated.default_template == "Default prompt"
        template = template_by_name("Default prompt", templates)
        assert template is not None
        assert template.mode == MODE_CHAT
        assert template.prompt == expected_text


def test_migrate_falls_back_when_default_template_is_missing(tmp_path):
    templates = tmp_path / "templates.json"
    migrated = migrate_legacy_templates(
        Settings(default_template="Missing Template"),
        settings_path=tmp_path / "missing-settings.json",
        prompts_dir=tmp_path / "missing-prompts",
        templates_path=templates,
    )
    assert migrated.default_template == DEFAULT_TEMPLATE
    assert templates.exists()
    assert list_user_templates(templates) == []
