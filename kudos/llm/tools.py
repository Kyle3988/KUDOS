"""Tool definitions and dispatch for the chat engine.

V1 exposes two tools: note_character (durable character facts, replacing KUNO's
character-development agent) and save_memory (long-term memory). Adding a tool
means adding a schema here, a dispatch branch, and (if it needs side effects)
handling in the engine.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

TOOL_NOTE_CHARACTER = "note_character"
TOOL_SAVE_MEMORY = "save_memory"

TOOL_NAMES = (TOOL_NOTE_CHARACTER, TOOL_SAVE_MEMORY)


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
                    "Never use it for the user's traits or temporary emotions."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "note": {
                            "type": "string",
                            "description": "One concise sentence describing the fact.",
                        }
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
                    "automatically; use this for things that must survive."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "content": {
                            "type": "string",
                            "description": "One concise sentence to remember.",
                        }
                    },
                    "required": ["content"],
                },
            },
        },
    ]


def execute_tool(name: str, arguments: str) -> ToolResult:
    """Validate and run a tool call. Returns the result plus parsed arguments.

    Side effects (appending notes/memories) are applied by the engine based on
    `data`; this function itself is pure.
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

    return ToolResult(False, f"Unknown tool: {name}", {})