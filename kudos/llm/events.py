"""Stream event dataclasses shared by the client, engine, and UI.

The client yields llm-level deltas (content / reasoning / tool-call fragments).
The engine wraps those in higher-level events (tool activity, saved memory,
turn completion) that the UI consumes.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ReasoningDelta:
    """A fragment of the model's native reasoning (thinking) output.

    `speaker` is the persona id when a Scene-mode persona is generating;
    ``None`` means the Narrator (or a 1:1 chat assistant).
    """

    text: str
    speaker: str | None = None


@dataclass
class ContentDelta:
    """A fragment of the model's visible reply.

    `speaker` carries the same attribution as :attr:`ReasoningDelta.speaker`
    so the UI can tell Narrator narration from persona speech while streaming.
    """

    text: str
    speaker: str | None = None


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
    back. ``speaker`` is the persona id for tool calls a Scene-mode persona
    made during its own round; ``None`` for Narrator/1:1 calls.
    """

    name: str
    call_id: str = ""
    arguments: str = ""
    """Raw JSON arguments the model supplied for the call."""
    result: str = ""
    """Result message recorded for the call (prefixed with "Error:" on failure)."""
    speaker: str | None = None


@dataclass
class MemorySaved:
    """Engine-level notice that a background long-term memory was recorded.

    Emitted for automatic conversation summaries (which have no tool-call
    entry). Entry-tool writes are reported through :class:`ToolActivity` only.
    """

    content: str


@dataclass
class TurnDone:
    """The assistant finished its turn; `reply` is the final visible text."""

    reply: str


@dataclass
class PersonaRefused:
    """A Scene-mode persona chose not to comment on the moment.

    Refusal is intended behaviour (no "everyone must speak" effect): the
    engine detected the persona's silence marker, recorded it (attributed to
    the persona) as the trigger's result so the Narrator learns the persona
    stayed silent, and announced it to the UI.
    """

    persona_id: str
    name: str