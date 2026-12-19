"""Tool definitions and dispatch for the chat engine.

V1.0.0 exposes seven tools:

- ``note_character`` / ``save_memory`` - the original 1:1 tools. Both accept
  an optional ``persona_id`` in Scene chats so a persona can own its notes
  and memories.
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

import json
from dataclasses import dataclass, field
from typing import Any

TOOL_NOTE_CHARACTER = "note_character"
TOOL_SAVE_MEMORY = "save_memory"
TOOL_TRIGGER_PERSONA = "trigger_persona"
TOOL_CREATE_PERSONA = "create_persona"
TOOL_LIST_PERSONAS = "list_personas"
TOOL_DEACTIVATE_PERSONA = "deactivate_persona"
TOOL_REACTIVATE_PERSONA = "reactivate_persona"

TOOL_NAMES = (
    TOOL_NOTE_CHARACTER,
    TOOL_SAVE_MEMORY,
    TOOL_TRIGGER_PERSONA,
    TOOL_CREATE_PERSONA,
    TOOL_LIST_PERSONAS,
    TOOL_DEACTIVATE_PERSONA,
    TOOL_REACTIVATE_PERSONA,
)

SCENE_TOOLS = TOOL_NAMES[2:]
"""Tools that only make sense in Scene mode (Narrator-only)."""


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
                "name": TOOL_NOTE_CHARACTER,
                "description": (
                    "Record a durable fact about the character(s) you are playing "
                    "(personality trait, preference, relationship, backstory fact, "
                    "motivation, or fear). Only for clearly new, lasting information. "
                    "Never use it for the user's traits or temporary emotions. "
                    "In a scene, pass persona_id to attach the note to a specific "
                    "persona."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "note": {
                            "type": "string",
                            "description": "One concise sentence describing the fact.",
                        },
                        "persona_id": {
                            "type": "string",
                            "description": (
                                "Optional persona id the note belongs to "
                                "(scene chats only)."
                            ),
                        },
                    },
                    "required": ["note"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_SAVE_MEMORY,
                "description": (
                    "Save an important fact from the conversation into long-term "
                    "memory (decisions, plans, established story state, things the "
                    "user asked to remember). Older messages are summarized "
                    "automatically; use this for things that must survive. "
                    "In a scene, pass persona_id to store the memory with a "
                    "specific persona."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": "One concise sentence to remember.",
                        },
                        "persona_id": {
                            "type": "string",
                            "description": (
                                "Optional persona id the memory belongs to "
                                "(scene chats only)."
                            ),
                        },
                    },
                    "required": ["content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": TOOL_TRIGGER_PERSONA,
                "description": (
                    "Give a persona the floor: they respond to the current moment "
                    "and the scene continues from what they say. Every word a "
                    "persona speaks must go through this tool - never write their "
                    "lines yourself. Optionally include a direction (e.g. 'make an "
                    "excuse and leave'). Only trigger active personas; the same "
                    "persona can be triggered more than once."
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
                                "Optional direction for what the persona should "
                                "say or do in this moment."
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


def execute_tool(name: str, arguments: str) -> ToolResult:
    """Validate and run a tool call. Returns the result plus parsed arguments.

    Side effects (notes, memories, cast changes) are applied by the engine
    based on `data`; this function itself is pure.
    """
    try:
        parsed = json.loads(arguments) if arguments.strip() else {}
    except json.JSONDecodeError:
        return ToolResult(False, "Invalid JSON arguments for tool call.", {})
    if not isinstance(parsed, dict):
        return ToolResult(False, "Tool arguments must be a JSON object.", {})

    if name == TOOL_NOTE_CHARACTER:
        note = str(parsed.get("note") or "").strip()
        if not note:
            return ToolResult(False, "Missing required argument: note.", parsed)
        return ToolResult(True, "Character note recorded.", parsed | {"note": note})

    if name == TOOL_SAVE_MEMORY:
        content = str(parsed.get("content") or "").strip()
        if not content:
            return ToolResult(False, "Missing required argument: content.", parsed)
        return ToolResult(True, "Saved to long-term memory.", parsed | {"content": content})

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