from kudos.llm.tools import (
    SCENE_TOOLS,
    TOOL_NOTE_CHARACTER,
    TOOL_SAVE_MEMORY,
    execute_tool,
    tool_schemas,
)


def test_schemas_shape():
    schemas = tool_schemas()
    names = {schema["function"]["name"] for schema in schemas}
    assert names == {
        TOOL_NOTE_CHARACTER,
        TOOL_SAVE_MEMORY,
        *SCENE_TOOLS,
    }
    for schema in schemas:
        assert schema["type"] == "function"
        params = schema["function"]["parameters"]
        assert params["type"] == "object"
        assert "properties" in params


def test_note_character_ok():
    result = execute_tool(TOOL_NOTE_CHARACTER, '{"note": "Kudos loves Earl Grey."}')
    assert result.ok
    assert result.data["note"] == "Kudos loves Earl Grey."


def test_note_character_missing_note():
    result = execute_tool(TOOL_NOTE_CHARACTER, "{}")
    assert not result.ok
    assert "note" in result.message


def test_save_memory_ok():
    result = execute_tool(TOOL_SAVE_MEMORY, '{"content": "The user plans a heist."}')
    assert result.ok
    assert result.data["content"] == "The user plans a heist."


def test_save_memory_empty_content():
    result = execute_tool(TOOL_SAVE_MEMORY, '{"content": "   "}')
    assert not result.ok


def test_invalid_json():
    result = execute_tool(TOOL_NOTE_CHARACTER, "{not json")
    assert not result.ok
    assert "JSON" in result.message


def test_non_object_arguments():
    result = execute_tool(TOOL_NOTE_CHARACTER, '["list"]')
    assert not result.ok


def test_unknown_tool():
    result = execute_tool("launch_missiles", "{}")
    assert not result.ok
    assert "Unknown tool" in result.message

def test_trigger_persona_ok():
    from kudos.llm.tools import TOOL_TRIGGER_PERSONA

    result = execute_tool(TOOL_TRIGGER_PERSONA, '{"persona_id": "kevin"}')
    assert result.ok
    assert result.data["persona_id"] == "kevin"


def test_trigger_persona_missing_id():
    from kudos.llm.tools import TOOL_TRIGGER_PERSONA

    result = execute_tool(TOOL_TRIGGER_PERSONA, "{}")
    assert not result.ok
    assert "persona_id" in result.message


def test_create_persona_ok():
    from kudos.llm.tools import TOOL_CREATE_PERSONA

    result = execute_tool(TOOL_CREATE_PERSONA, '{"name": "  Kevin  "}')
    assert result.ok
    assert result.data["name"] == "Kevin"


def test_cast_tools_missing_id():
    from kudos.llm.tools import (
        TOOL_DEACTIVATE_PERSONA,
        TOOL_REACTIVATE_PERSONA,
    )

    for tool in (TOOL_DEACTIVATE_PERSONA, TOOL_REACTIVATE_PERSONA):
        result = execute_tool(tool, "{}")
        assert not result.ok
        assert "persona_id" in result.message


def test_list_personas_ok():
    from kudos.llm.tools import TOOL_LIST_PERSONAS

    result = execute_tool(TOOL_LIST_PERSONAS, "")
    assert result.ok


def test_note_character_with_persona_id():
    result = execute_tool(
        TOOL_NOTE_CHARACTER, '{"note": "Kevin owes money.", "persona_id": "kevin"}'
    )
    assert result.ok
    assert result.data["persona_id"] == "kevin"


def test_invalid_json_message_unchanged():
    result = execute_tool(TOOL_NOTE_CHARACTER, "{not json")
    assert not result.ok
    assert result.message == "Invalid JSON arguments for tool call."
