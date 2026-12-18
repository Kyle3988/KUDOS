"""Stream event dataclasses shared by the client, engine, and UI.

The client yields llm-level deltas (content / reasoning / tool-call fragments).
The engine wraps those in higher-level events (tool activity, saved memory,
turn completion) that the UI consumes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ReasoningDelta:
    """A fragment of the model's native reasoning (thinking) output."""

    text: str


@dataclass
class ContentDelta:
    """A fragment of the model's visible reply."""

    text: str


@dataclass
class ToolCallDelta:
    """A fragment of a streamed tool call.

    OpenAI streams tool calls in pieces keyed by `index`; consumers accumulate
    by index until the stream ends, then parse `arguments` as JSON.
    """

    index: int
    call_id: str | None = None
    name: str | None = None
    arguments: str = ""


@dataclass
class ToolActivity:
    """Engine-level notice that a tool was executed for the user.

    Carries the full call payload (id, arguments, result message) so the UI
    can render an expandable entry with exactly what was sent and what came
    back.
    """

    name: str
    call_id: str = ""
    arguments: str = ""
    """Raw JSON arguments the model supplied for the call."""
    result: str = ""
    """Result message recorded for the call (prefixed with "Error:" on failure)."""


@dataclass
class MemorySaved:
    """Engine-level notice that a long-term memory was recorded."""

    content: str


@dataclass
class TurnDone:
    """The assistant finished its turn; `reply` is the final visible text."""

    reply: str