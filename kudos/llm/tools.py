"""Tool definitions and dispatch for the chat engine.

Structured entries live in two stores: **character notes** (durable facts that
affect a character/persona) and **memories** (everything else). Four shared
tools operate on both stores, selected by ``kind`` (``character_note`` or
``memory``) and keyed by ``title``:

- ``list_entries(kind)`` - discover existing titles/content before acting.
- ``create_entry(kind, title, content)`` - create a new entry; existing titles
  (matched case-insensitively after trimming/collapsing whitespace) are
  rejected with a clear error directing the model to ``edit_entry``.
- ``edit_entry(kind, title, content)`` - replace an existing entry's content.
- ``delete_entry(kind, title)`` - delete an existing entry by title.

Scene-mode cast tools are also defined here:

- ``trigger_persona`` - the Narrator gives a persona the floor (optionally
  with direction); the engine waits for the persona's output.
- ``create_persona`` / ``list_personas`` / ``deactivate_persona`` /
  ``reactivate_persona`` - cast management. Personas are never deleted:
  deactivation only flips their active flag.

Adding a tool means adding a schema here, a dispatch branch, and (if it needs
side effects) handling in the engine. This module stays pure: it validates
arguments and returns parsed data; the engine applies side effects from
``ToolResult.data`` so session mutation lives in one place.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any

from kudos.core.session import (
    ENTRY_KIND_CHARACTER_NOTE,
    ENTRY_KIND_MEMORY,
    ENTRY_KINDS,
)

TOOL_LIST_ENTRIES = "list_entries"
TOOL_CREATE_ENTRY = "create_entry"
TOOL_EDIT_ENTRY = "edit_entry"
TOOL_DELETE_ENTRY = "delete_entry"
TOOL_TRIGGER_PERSONA = "trigger_persona"
TOOL_CREATE_PERSONA = "create_persona"
TOOL_LIST_PERSONAS = "list_personas"
TOOL_DEACTIVATE_PERSONA = "deactivate_persona"
TOOL_REACTIVATE_PERSONA = "reactivate_persona"

ENTRY_TOOLS = (
    TOOL_LIST_ENTRIES,
    TOOL_CREATE_ENTRY,
    TOOL_EDIT_ENTRY,
    TOOL_DELETE_ENTRY,
)

SCENE_TOOLS = (
    TOOL_TRIGGER_PERSONA,
    TOOL_CREATE_PERSONA,
    TOOL_LIST_PERSONAS,
    TOOL_DEACTIVATE_PERSONA,
    TOOL_REACTIVATE_PERSONA,
)
"""Tools that only make sense in Scene mode (Narrator-only)."""

TOOL_NAMES = ENTRY_TOOLS + SCENE_TOOLS

_KIND_DESCRIPTION = (
    "Which store: 'character_note' for durable facts that affect a character "
    "or persona (personality, preferences, relationships, backstory, "
    "motivations, fears); 'memory' for everything else (plans, world/story "
    "state, facts the user asked to remember). Never write the same fact to "
    "both stores."
)
_TITLE_DESCRIPTION = (
    "Short identifying title. Titles are trimmed, internal whitespace is "
    "collapsed to single spaces, and matching is case-insensitive. Use "
    "list_entries to discover existing titles before editing or deleting."
)
_CONTENT_DESCRIPTION = (
    "The entry's content: concise, durable, and non-empty. Character-affecting "
    "facts belong in character_note; all other facts belong in memory."
)
_PERSONA_ID_DESCRIPTION = (
    "Optional Scene-mode persona id (or name) whose entries to use. Omit for "
    "chat-level/shared entries. 1:1 chats ignore this field."
)


PERSONA_TOOL_NAMES = ENTRY_TOOLS
"""Tools offered to Scene-mode personas: only their own structured entries."""


def persona_tool_schemas() -> list[dict[str, Any]]:
    """OpenAI-format tool definitions offered to a Scene-mode persona.

    Personas only get the four structured-entry tools, written in their own
    first-person context. There is **no** ``persona_id`` parameter (the owning
    persona is implicit and enforced by the engine) and no cast/Narrator tool.
    """
    persona_kind = (
        "Which of your own stores: 'character_note' for durable facts about "
        "yourself (personality, preferences, relationships, backstory, "
        "motivations, fears); 'memory' for things you want to remember later "
        "in the story (promises, secrets, injuries, changed status, important "
        "events). Never write the same fact to both stores."
    )
    persona_title = (
        "Short identifying title for one of your entries. Titles are trimmed, "
        "internal whitespace is collapsed, and matching is case-insensitive. "
        "Use list_entries to discover your existing titles before editing or "
        "deleting."
    )
    persona_content = (
        "The entry's content: one concise, durable fact about yourself (for "
        "character_note) or something worth remembering later (for memory)."
    )
    descriptions = {
        TOOL_LIST_ENTRIES: (
            "List all entries in one of your own stores ('character_note' or "
            "'memory') with their titles and content. Use this to see what "
            "you already recorded before creating, editing, or deleting so "
            "you do not duplicate or overwrite anything."
        ),
        TOOL_CREATE_ENTRY: (
            "Create a new titled entry in one of your own stores. Use kind "
            "'character_note' for a lasting fact about yourself (personality "
            "trait, preference, relationship, backstory, motivation, fear) or "
            "kind 'memory' for something you want to remember later (a "
            "promise, secret, injury, changed status, important event). Use "
            "sparingly for durable facts, never transient moods or every "
            "exchange, and never write the same fact to both stores. Fails "
            "with a clear error if that title already exists or the fact is "
            "already recorded - use edit_entry instead."
        ),
        TOOL_EDIT_ENTRY: (
            "Replace the content of one of your existing entries selected by "
            "kind and title. Titles are trimmed, internal whitespace is "
            "collapsed, and matching is case-insensitive. Fails when no entry "
            "has that title; use list_entries to discover your titles first."
        ),
        TOOL_DELETE_ENTRY: (
            "Delete one of your existing entries selected by kind and title. "
            "Titles are trimmed, internal whitespace is collapsed, and "
            "matching is case-insensitive. Fails when no entry has that "
            "title; use list_entries to discover your titles first."
        ),
    }
    base_schemas = {
        schema["function"]["name"]: schema for schema in tool_schemas()
    }
    schemas: list[dict[str, Any]] = []
    for name in PERSONA_TOOL_NAMES:
        schema = copy.deepcopy(base_schemas[name])
        function = schema["function"]
        function["description"] = descriptions[name]
        properties = function["parameters"]["properties"]
        properties.pop("persona_id", None)
        if "kind" in properties:
            properties["kind"]["description"] = persona_kind
        if "title" in properties:
            properties["title"]["description"] = persona_title
        if "content" in properties:
            properties["content"]["description"] = persona_content
        schemas.append(schema)
    return schemas


def _kind_property() -> dict[str, Any]:
    return {
        "type": "string",
        "enum": list(ENTRY_KINDS),
        "description": _KIND_DESCRIPTION,
    }


def _persona_id_property() -> dict[str, Any]:
    return {"type": "string", "description": _PERSONA_ID_DESCRIPTION}


@dataclass
class ToolResult:
    ok: bool
    message: str
    data: dict[str, Any] = field(default_factory=dict)


def tool_schemas() -> list[dict[str, Any]]:
    """OpenAI-format tool definitions sent with chat requests."""
    return [
        {
            "type": "function",
            "function": {
                "name": TOOL_LIST_ENTRIES,
                "description": (
                    "List all stored entries of one kind ('character_note' or "
                    "'memory') with their titles and content. Use this to "
                    "discover existing entries before creating, editing, or "
                    "deleting so you do not duplicate or overwrite anything. "
                    "Titles are matched case-insensitively."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": _kind_property(),
                        "persona_id": _persona_id_property(),
                    },
                    "required": ["kind"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_CREATE_ENTRY,
                "description": (
                    "Create a new titled entry in one store. Use kind "
                    "'character_note' for facts that affect a character/persona "
                    "(personality, preferences, relationships, backstory, "
                    "motivations, fears) and kind 'memory' for everything else "
                    "(plans, established world/story state, facts the user "
                    "asked to remember). Never write the same fact to both. "
                    "Fails with a clear error if an entry with that title "
                    "already exists (matched case-insensitively after trimming "
                    "and whitespace collapsing) - use edit_entry instead. "
                    "Title and content are trimmed; both must be non-empty."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": _kind_property(),
                        "title": {
                            "type": "string",
                            "description": _TITLE_DESCRIPTION,
                        },
                        "content": {
                            "type": "string",
                            "description": _CONTENT_DESCRIPTION,
                        },
                        "persona_id": _persona_id_property(),
                    },
                    "required": ["kind", "title", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_EDIT_ENTRY,
                "description": (
                    "Replace the content of an existing entry selected by kind "
                    "and title. Titles are trimmed, internal whitespace is "
                    "collapsed, and matching is case-insensitive. Fails with a "
                    "clear error when no entry has that title; use "
                    "list_entries to discover the available titles first."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": _kind_property(),
                        "title": {
                            "type": "string",
                            "description": _TITLE_DESCRIPTION,
                        },
                        "content": {
                            "type": "string",
                            "description": _CONTENT_DESCRIPTION,
                        },
                        "persona_id": _persona_id_property(),
                    },
                    "required": ["kind", "title", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_DELETE_ENTRY,
                "description": (
                    "Delete an existing entry selected by kind and title. "
                    "Titles are trimmed, internal whitespace is collapsed, and "
                    "matching is case-insensitive. Fails with a clear error "
                    "when no entry has that title; use list_entries to "
                    "discover the available titles first."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "kind": _kind_property(),
                        "title": {
                            "type": "string",
                            "description": _TITLE_DESCRIPTION,
                        },
                        "persona_id": _persona_id_property(),
                    },
                    "required": ["kind", "title"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_TRIGGER_PERSONA,
                "description": (
                    "Give a persona the floor: they react to the current moment "
                    "from their own personality and agency, and the scene "
                    "continues from what they say or do. Every word a persona "
                    "speaks or action they take must go through this tool - never "
                    "write their lines or actions yourself. Usually omit "
                    "direction so the persona reacts freely. Only pass direction "
                    "when the plot requires specific information or the story "
                    "needs to influence a character in a particular way; never "
                    "use it for ordinary conversation or interactive moments. "
                    "Only trigger active personas; the same persona can be "
                    "triggered more than once."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "persona_id": {
                            "type": "string",
                            "description": "The id of the persona to trigger.",
                        },
                        "direction": {
                            "type": "string",
                            "description": (
                                "Optional and rarely used. Omit for normal "
                                "interaction so the persona can react freely. Only "
                                "provide it when the plot demands a specific beat "
                                "or the story needs to nudge the character's "
                                "course of action; never lines or choreography."
                            ),
                        },
                    },
                    "required": ["persona_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_CREATE_PERSONA,
                "description": (
                    "Create a new persona for the scene with a name and a "
                    "one-sentence description. They start active. Personas are "
                    "never deleted, only deactivated."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "name": {
                            "type": "string",
                            "description": "The persona's name.",
                        },
                        "description": {
                            "type": "string",
                            "description": "One-sentence description.",
                        },
                    },
                    "required": ["name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_LIST_PERSONAS,
                "description": (
                    "List the whole cast - active and deactivated - with each "
                    "persona's id, status, and one-sentence description, so you "
                    "can decide who fits or is worth bringing back."
                ),
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_DEACTIVATE_PERSONA,
                "description": (
                    "Write a persona out of the scene with an in-story reason "
                    "(e.g. Kevin heads home early). They keep their memories and "
                    "character notes and can be reactivated later; this never "
                    "deletes them."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "persona_id": {
                            "type": "string",
                            "description": "The id of the persona to deactivate.",
                        },
                        "reason": {
                            "type": "string",
                            "description": "In-story reason for leaving the scene.",
                        },
                    },
                    "required": ["persona_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_REACTIVATE_PERSONA,
                "description": (
                    "Bring a deactivated persona back into the scene with their "
                    "memories and character notes intact, instead of creating a "
                    "duplicate."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "persona_id": {
                            "type": "string",
                            "description": "The id of the persona to reactivate.",
                        },
                    },
                    "required": ["persona_id"],
                },
            },
        },
    ]


def _normalize_kind(parsed: dict[str, Any]) -> tuple[str | None, str]:
    raw_kind = parsed.get("kind")
    if raw_kind is None or not str(raw_kind).strip():
        return None, (
            "Missing required argument: kind ('character_note' or 'memory')."
        )
    kind = str(raw_kind).strip().lower()
    if kind not in ENTRY_KINDS:
        return None, (
            f"Invalid kind '{raw_kind}'. Use 'character_note' or 'memory'."
        )
    return kind, ""


def _validate_entry_tool(name: str, parsed: dict[str, Any]) -> ToolResult:
    kind, error = _normalize_kind(parsed)
    if kind is None:
        return ToolResult(False, error, parsed)
    data: dict[str, Any] = dict(parsed)
    data["kind"] = kind
    if name != TOOL_LIST_ENTRIES:
        title = " ".join(str(parsed.get("title") or "").split())
        if not title:
            return ToolResult(False, "Missing required argument: title.", parsed)
        data["title"] = title
    if name in (TOOL_CREATE_ENTRY, TOOL_EDIT_ENTRY):
        content = str(parsed.get("content") or "").strip()
        if not content:
            return ToolResult(False, "Missing required argument: content.", parsed)
        data["content"] = content
    raw_persona = parsed.get("persona_id")
    if raw_persona is not None:
        persona_id = str(raw_persona).strip()
        if persona_id:
            data["persona_id"] = persona_id
        else:
            data.pop("persona_id", None)
    return ToolResult(True, "Entry operation ready.", data)


def execute_tool(name: str, arguments: str) -> ToolResult:
    """Validate and run a tool call. Returns the result plus parsed arguments.

    Side effects (entries, cast changes) are applied by the engine based on
    `data`; this function itself is pure. Entry operations are additionally
    checked against the target store by the engine (duplicate/missing titles).
    """
    try:
        parsed = json.loads(arguments) if arguments.strip() else {}
    except json.JSONDecodeError:
        return ToolResult(False, "Invalid JSON arguments for tool call.", {})
    if not isinstance(parsed, dict):
        return ToolResult(False, "Tool arguments must be a JSON object.", {})

    if name in ENTRY_TOOLS:
        return _validate_entry_tool(name, parsed)

    if name == TOOL_TRIGGER_PERSONA:
        persona_id = str(parsed.get("persona_id") or "").strip()
        if not persona_id:
            return ToolResult(False, "Missing required argument: persona_id.", parsed)
        return ToolResult(True, "Persona triggered.", parsed)

    if name == TOOL_CREATE_PERSONA:
        persona_name = str(parsed.get("name") or "").strip()
        if not persona_name:
            return ToolResult(False, "Missing required argument: name.", parsed)
        return ToolResult(True, "Persona created.", parsed | {"name": persona_name})

    if name == TOOL_LIST_PERSONAS:
        return ToolResult(True, "Cast listed.", parsed)

    if name == TOOL_DEACTIVATE_PERSONA:
        persona_id = str(parsed.get("persona_id") or "").strip()
        if not persona_id:
            return ToolResult(False, "Missing required argument: persona_id.", parsed)
        return ToolResult(True, "Persona deactivated.", parsed)

    if name == TOOL_REACTIVATE_PERSONA:
        persona_id = str(parsed.get("persona_id") or "").strip()
        if not persona_id:
            return ToolResult(False, "Missing required argument: persona_id.", parsed)
        return ToolResult(True, "Persona reactivated.", parsed)

    return ToolResult(False, f"Unknown tool: {name}", {})
