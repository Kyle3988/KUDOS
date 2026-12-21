from kudos.llm.tools import (
    ENTRY_KINDS,
    ENTRY_TOOLS,
    PERSONA_TOOL_NAMES,
    SCENE_TOOLS,
    TOOL_CREATE_ENTRY,
    TOOL_CREATE_PERSONA,
    TOOL_DEACTIVATE_PERSONA,
    TOOL_DELETE_ENTRY,
    TOOL_EDIT_ENTRY,
    TOOL_LIST_ENTRIES,
    TOOL_LIST_PERSONAS,
    TOOL_REACTIVATE_PERSONA,
    TOOL_TRIGGER_PERSONA,
    execute_tool,
    persona_tool_schemas,
    tool_schemas,
)


def test_schemas_shape():
    schemas = tool_schemas()
    names = {schema["function"]["name"] for schema in schemas}
    assert names == {*ENTRY_TOOLS, *SCENE_TOOLS}
    assert names == {
        TOOL_LIST_ENTRIES,
        TOOL_CREATE_ENTRY,
        TOOL_EDIT_ENTRY,
        TOOL_DELETE_ENTRY,
        TOOL_TRIGGER_PERSONA,
        TOOL_CREATE_PERSONA,
        TOOL_LIST_PERSONAS,
        TOOL_DEACTIVATE_PERSONA,
        TOOL_REACTIVATE_PERSONA,
    }
    for schema in schemas:
        assert schema["type"] == "function"
        params = schema["function"]["parameters"]
        assert params["type"] == "object"
        assert "properties" in params


def test_entry_schemas_describe_kind_split_and_normalization():
    schemas = {s["function"]["name"]: s["function"] for s in tool_schemas()}
    for name in ENTRY_TOOLS:
        kind = schemas[name]["parameters"]["properties"]["kind"]
        assert kind["enum"] == list(ENTRY_KINDS)
        description = schemas[name]["description"].lower()
        assert "character_note" in description or "kind" in description
        assert "case-insensitive" in description or "case-insensitive" in (
            kind["description"].lower()
        )
    create = schemas[TOOL_CREATE_ENTRY]
    assert create["parameters"]["required"] == ["kind", "title", "content"]
    desc = create["description"].lower()
    assert "character/persona" in desc
    assert "never write the same fact to both" in desc
    assert "edit_entry" in desc
    assert "case-insensitive" in desc
    assert "trimmed" in desc
    # Scene scoping is optional on the shared tools.
    assert "persona_id" in create["parameters"]["properties"]
    assert "persona_id" not in create["parameters"]["required"]
    assert schemas[TOOL_LIST_ENTRIES]["parameters"]["required"] == ["kind"]
    assert schemas[TOOL_EDIT_ENTRY]["parameters"]["required"] == [
        "kind",
        "title",
        "content",
    ]
    assert schemas[TOOL_DELETE_ENTRY]["parameters"]["required"] == ["kind", "title"]


def test_persona_tool_schemas_only_own_entry_tools_without_persona_id():
    schemas = persona_tool_schemas()
    names = [schema["function"]["name"] for schema in schemas]
    assert names == list(PERSONA_TOOL_NAMES)
    assert tuple(names) == ENTRY_TOOLS
    # No cast or narrator tools leak to a persona.
    assert not set(names) & set(SCENE_TOOLS)
    by_name = {schema["function"]["name"]: schema["function"] for schema in schemas}
    for function in by_name.values():
        assert "persona_id" not in function["parameters"]["properties"]
        description = function["description"].lower()
        assert "your" in description
    create = by_name[TOOL_CREATE_ENTRY]
    assert "character_note" in create["description"]
    assert "memory" in create["description"]
    assert "sparingly" in create["description"].lower()
    assert "never write the same fact to both stores" in create["description"]
    kind = create["parameters"]["properties"]["kind"]
    assert kind["enum"] == list(ENTRY_KINDS)
    assert "yourself" in kind["description"]
    assert by_name[TOOL_LIST_ENTRIES]["parameters"]["required"] == ["kind"]
    assert by_name[TOOL_CREATE_ENTRY]["parameters"]["required"] == [
        "kind",
        "title",
        "content",
    ]
    assert by_name[TOOL_EDIT_ENTRY]["parameters"]["required"] == [
        "kind",
        "title",
        "content",
    ]
    assert by_name[TOOL_DELETE_ENTRY]["parameters"]["required"] == ["kind", "title"]
    # Persona schemas are independent of the Narrator/1:1 schemas, which
    # keep their optional persona_id scoping and cast tools.
    narrator_schemas = {s["function"]["name"]: s["function"] for s in tool_schemas()}
    for name in ENTRY_TOOLS:
        assert "persona_id" in narrator_schemas[name]["parameters"]["properties"]
    # Mutating a persona schema does not affect later/base schema calls.
    before = by_name[TOOL_CREATE_ENTRY]["parameters"]["properties"]["title"][
        "description"
    ]
    by_name[TOOL_CREATE_ENTRY]["parameters"]["properties"]["title"]["description"] = "x"
    fresh = persona_tool_schemas()[1]["function"]["parameters"]["properties"]["title"][
        "description"
    ]
    assert fresh == before


def test_list_entries_ok():
    result = execute_tool(TOOL_LIST_ENTRIES, '{"kind": "character_note"}')
    assert result.ok
    assert result.data["kind"] == "character_note"
    result = execute_tool(TOOL_LIST_ENTRIES, '{"kind": " Memory "}')
    assert result.ok
    assert result.data["kind"] == "memory"


def test_list_entries_missing_or_invalid_kind():
    missing = execute_tool(TOOL_LIST_ENTRIES, "{}")
    assert not missing.ok
    assert "kind" in missing.message
    blank = execute_tool(TOOL_LIST_ENTRIES, '{"kind": "   "}')
    assert not blank.ok
    assert "kind" in blank.message
    invalid = execute_tool(TOOL_LIST_ENTRIES, '{"kind": "journal"}')
    assert not invalid.ok
    assert "Invalid kind" in invalid.message
    assert "character_note" in invalid.message and "memory" in invalid.message


def test_create_entry_ok_normalizes_title_and_content():
    result = execute_tool(
        TOOL_CREATE_ENTRY,
        '{"kind": "character_note", "title": "  Loves   Earl Grey  ", '
        '"content": "  Kudos adores a warm cup.  "}',
    )
    assert result.ok
    assert result.data["kind"] == "character_note"
    assert result.data["title"] == "Loves Earl Grey"
    assert result.data["content"] == "Kudos adores a warm cup."


def test_create_entry_missing_title_or_content():
    no_title = execute_tool(
        TOOL_CREATE_ENTRY,
        '{"kind": "memory", "title": "  ", "content": "User likes tea."}',
    )
    assert not no_title.ok
    assert "title" in no_title.message
    no_content = execute_tool(
        TOOL_CREATE_ENTRY,
        '{"kind": "memory", "title": "Tea", "content": "   "}',
    )
    assert not no_content.ok
    assert "content" in no_content.message


def test_create_entry_invalid_kind():
    result = execute_tool(
        TOOL_CREATE_ENTRY,
        '{"kind": "fact", "title": "Tea", "content": "User likes tea."}',
    )
    assert not result.ok
    assert "Invalid kind" in result.message


def test_edit_and_delete_entry_validation():
    edit = execute_tool(
        TOOL_EDIT_ENTRY,
        '{"kind": "memory", "title": " Tea ", "content": " New tea. "}',
    )
    assert edit.ok
    assert edit.data["title"] == "Tea"
    assert edit.data["content"] == "New tea."

    edit_missing = execute_tool(
        TOOL_EDIT_ENTRY, '{"kind": "memory", "title": "Tea", "content": " "}'
    )
    assert not edit_missing.ok
    assert "content" in edit_missing.message

    delete = execute_tool(
        TOOL_DELETE_ENTRY, '{"kind": "memory", "title": " Tea "}'
    )
    assert delete.ok
    assert delete.data["title"] == "Tea"

    delete_missing_title = execute_tool(
        TOOL_DELETE_ENTRY, '{"kind": "memory", "title": ""}'
    )
    assert not delete_missing_title.ok
    assert "title" in delete_missing_title.message


def test_entry_tools_preserve_trimmed_persona_id():
    result = execute_tool(
        TOOL_CREATE_ENTRY,
        '{"kind": "character_note", "title": "Debt", '
        '"content": "Kevin owes money.", "persona_id": " kevin "}',
    )
    assert result.ok
    assert result.data["persona_id"] == "kevin"


def test_invalid_json():
    result = execute_tool(
        TOOL_CREATE_ENTRY,
        "{not json",
    )
    assert not result.ok
    assert "JSON" in result.message


def test_non_object_arguments():
    result = execute_tool(TOOL_CREATE_ENTRY, '["list"]')
    assert not result.ok


def test_unknown_tool():
    result = execute_tool("launch_missiles", "{}")
    assert not result.ok
    assert "Unknown tool" in result.message


def test_trigger_persona_ok():
    result = execute_tool(TOOL_TRIGGER_PERSONA, '{"persona_id": "kevin"}')
    assert result.ok
    assert result.data["persona_id"] == "kevin"


def test_trigger_persona_schema_discourages_needless_direction():
    schemas = {s["function"]["name"]: s["function"] for s in tool_schemas()}
    trigger = schemas[TOOL_TRIGGER_PERSONA]
    assert trigger["parameters"]["required"] == ["persona_id"]
    assert "direction" in trigger["parameters"]["properties"]
    description = trigger["description"].lower()
    assert "usually omit direction" in description
    assert "never" in description and "ordinary conversation" in description
    direction = trigger["parameters"]["properties"]["direction"]["description"]
    assert "rarely used" in direction.lower()
    assert "react freely" in direction.lower()


def test_trigger_persona_missing_id():
    result = execute_tool(TOOL_TRIGGER_PERSONA, "{}")
    assert not result.ok
    assert "persona_id" in result.message


def test_create_persona_ok():
    result = execute_tool(TOOL_CREATE_PERSONA, '{"name": "  Kevin  "}')
    assert result.ok
    assert result.data["name"] == "Kevin"


def test_cast_tools_missing_id():
    for tool in (TOOL_DEACTIVATE_PERSONA, TOOL_REACTIVATE_PERSONA):
        result = execute_tool(tool, "{}")
        assert not result.ok
        assert "persona_id" in result.message


def test_list_personas_ok():
    result = execute_tool(TOOL_LIST_PERSONAS, "")
    assert result.ok


def test_invalid_json_message_unchanged():
    result = execute_tool(TOOL_CREATE_ENTRY, "{not json")
    assert not result.ok
    assert result.message == "Invalid JSON arguments for tool call."
