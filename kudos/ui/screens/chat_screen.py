"""Chat screen: transcript, streaming reply display, and turn control."""

from __future__ import annotations

import asyncio
import json
import time

from textual import work
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Button, Collapsible, Footer, Header, Input, Markdown, Static, TextArea
from textual.worker import Worker

from kudos import paths
from kudos.config import parse_auto_continue_delay
from kudos.core.engine import ChatEngine, EngineEvent, create_engine
from kudos.core.scene import SILENCE_MARKER, SceneEngine
from kudos.core.session import ChatSession, Message, ToolEvent, transcript_entries
from kudos.llm.client import LLMError, OpenAICompatibleClient
from kudos.llm.events import (
    ContentDelta,
    MemorySaved,
    PersonaRefused,
    ReasoningDelta,
    ToolActivity,
    TurnDone,
)
from kudos.ui.screens.rewind_screen import RewindScreen

# How often (seconds) streaming buffers are flushed into widgets.
FLUSH_INTERVAL = 0.2

# Human-readable collapsed titles for known tools; any other (present or
# future) tool falls back to "Used tool: <name>".
TOOL_SUMMARY_TITLES = {
    "list_entries": "Entries listed",
    "create_entry": "Entry created",
    "edit_entry": "Entry updated",
    "delete_entry": "Entry deleted",
    # Legacy tool names remain readable in older saved chats.
    "note_character": "Character note recorded",
    "save_memory": "Memory saved",
    "trigger_persona": "Persona given the floor",
    "create_persona": "Persona created",
    "list_personas": "Cast listed",
    "deactivate_persona": "Persona written out of the scene",
    "reactivate_persona": "Persona brought back",
}


def _format_tool_arguments(arguments: str) -> str:
    """Pretty-print tool-call arguments as indented key/value lines.

    A JSON object becomes one ``key: value`` line per key; other JSON values
    and non-JSON text are shown as-is; empty arguments become
    ``(no arguments)``.
    """
    text = arguments.strip()
    if not text:
        return "(no arguments)"
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text
    if not isinstance(parsed, dict):
        return json.dumps(parsed, ensure_ascii=False)
    if not parsed:
        return "(no arguments)"
    lines = []
    for key, value in parsed.items():
        rendered = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        lines.append(f"  {key}: {rendered}")
    return "\n".join(lines)


def _tool_entry_body(name: str, arguments: str, result: str) -> str:
    """Expanded-view text for one tool call: tool name, arguments, result."""
    lines = [f"Tool: {name}", "", "Arguments:", _format_tool_arguments(arguments)]
    if result:
        lines += ["", f"Result: {result}"]
    return "\n".join(lines)


class ChatScreen(Screen):
    """One conversation: live transcript, input, and generation control."""

    CSS = """
    #chat-header {
        height: 3;
        width: 100%;
        padding: 0 1;
        align: center middle;
    }
    #chat-title {
        width: 1fr;
        min-width: 20;
    }
    #chat-header Button {
        width: 12;
        margin-left: 1;
    }
    #chat-header #toggle-extra-info {
        width: 16;
    }
    #chat-header #rewind-chat {
        width: 12;
    }
    #chat-container {
        height: 1fr;
        width: 100%;
        padding: 1 2;
        scrollbar-size: 1 1;
    }
    #activity-indicator {
        height: 1;
        width: 100%;
        padding: 0 2;
        color: $text-muted;
    }
    #input-container {
        height: 8;
        width: 100%;
        padding: 1;
    }
    #user-input {
        width: 1fr;
        height: 6;
        min-height: 4;
    }
    #input-container Button {
        width: 12;
        height: 6;
        margin-left: 1;
    }
    .user-msg {
        width: 100%;
        padding: 1 2;
        margin-bottom: 1;
        background: $boost;
        border-left: solid $accent;
    }
    .speaker-box {
        width: 100%;
        height: auto;
        margin-bottom: 1;
        background: $panel;
        border: round $border;
    }
    .speaker-box .speaker-title {
        width: 100%;
        height: 1;
        padding: 0 1;
        background: $boost;
        color: $accent;
        text-style: bold;
    }
    .narrator-box, .assistant-box {
        border-left: solid $primary;
    }
    .narrator-box .speaker-title, .assistant-box .speaker-title {
        color: $primary;
    }
    .persona-box {
        background: $surface;
        border-left: solid $success;
    }
    .persona-box .speaker-title {
        color: $success;
    }
    .assistant-msg, .persona-msg {
        width: 100%;
        padding: 0 1;
    }
    .thinking-container {
        width: 100%;
        margin-bottom: 1;
        border-left: solid $warning;
    }
    .tool-container {
        width: 100%;
        margin-bottom: 1;
        border-left: solid $border;
    }
    .tool-body {
        padding: 0 2;
        color: $text-muted;
    }
    .reasoning-msg {
        color: $text-muted;
        padding: 1 2;
    }
    .system-msg {
        width: 100%;
        padding: 0 2;
        margin-bottom: 1;
        color: $text-muted;
    }
    """

    BINDINGS = [
        Binding("ctrl+enter", "submit_prompt", "Send", priority=True),
        Binding("ctrl+s", "stop_generation", "Stop", priority=True),
    ]

    def __init__(
        self,
        session: ChatSession,
        engine: ChatEngine,
        *,
        initial_input: str = "",
        auto_open: bool = False,
    ):
        super().__init__()
        self.session = session
        self.engine = engine
        self._initial_input = initial_input
        # Whether this chat should start with an AI-generated opening turn
        # (templates with "AI speaks first" and an empty opening field).
        self._auto_open = auto_open
        self._worker: Worker | None = None
        self._generating = False
        self._auto_continue_timer = None
        # Streaming state for the current tool-round.
        self._content_buf = ""
        self._reasoning_buf = ""
        self._content_md: Markdown | None = None
        self._content_box: Vertical | None = None
        self._reasoning_md: Markdown | None = None
        self._reasoning_box: Collapsible | None = None
        self._user_md: Markdown | None = None
        self._pending_text = ""
        self._last_flush = 0.0
        # Speaker of the block currently streaming (None = Narrator/1:1
        # assistant); deltas from a different speaker open a new block.
        self._stream_speaker: str | None = None
        # Whether Thinking blocks and tool-call entries are visible. Per
        # screen only; starts hidden for a clean transcript, revealed via the
        # header's "Show extra" button.
        self._show_extra_info = False

    # -- layout -------------------------------------------------------------

    def compose(self):
        yield Header(show_clock=True)
        with Horizontal(id="chat-header"):
            yield Input(value=self.session.title, id="chat-title")
            yield Button("Save", variant="success", id="save-chat")
            yield Button("Rewind", id="rewind-chat", disabled=True)
            yield Button("Show extra", id="toggle-extra-info")
            yield Button("Menu", id="back-menu")
        with VerticalScroll(id="chat-container"):
            pass
        yield Static("", id="activity-indicator")
        with Horizontal(id="input-container"):
            yield TextArea(id="user-input")
            yield Button("Send", variant="primary", id="send-btn")
            yield Button("Stop", variant="error", id="stop-btn", disabled=True)
        yield Footer()

    async def on_mount(self) -> None:
        await self._render_history()
        self.query_one("#activity-indicator", Static).display = False
        input_widget = self.query_one("#user-input", TextArea)
        if self._initial_input:
            input_widget.load_text(self._initial_input)
        input_widget.focus()
        self._sync_rewind_button()
        if self._auto_open and not self.session.messages:
            self._start_opening()

    async def on_unmount(self) -> None:
        self._cancel_auto_continue()
        await self.engine.client.aclose()

    async def _render_history(self) -> None:
        box = self.query_one("#chat-container", VerticalScroll)
        results = self._tool_results_by_call_id()
        for message in self.session.messages:
            for widget in self._widgets_for_message(message, results):
                await box.mount(widget)

    async def _rerender_history(self) -> None:
        """Rebuild the transcript widgets from the current session messages."""
        box = self.query_one("#chat-container", VerticalScroll)
        await box.remove_children()
        await self._render_history()

    def _tool_results_by_call_id(self) -> dict[str, tuple[str | None, str, list[ToolEvent]]]:
        """Map tool_call_id -> (speaker, result content, persona tool events).

        ``speaker`` is set on speaker-attributed trigger results (a persona's
        utterance or silence marker); those render as the persona's own block,
        while plain results render inside the collapsed tool entry.
        ``tool_events`` holds the persona's own note/memory tool calls made
        during its round, persisted for reload parity.
        """
        return {
            message.tool_call_id: (
                message.speaker,
                message.content,
                message.tool_events,
            )
            for message in self.session.messages
            if message.role == "tool" and message.tool_call_id
        }

    def _build_speaker_box(self, speaker: str | None, content: str) -> Vertical:
        """Construct one titled speaker box with its body Markdown widget.

        Shared by the streaming path and history reload. In Scene mode
        ``speaker=None`` is the Narrator; in 1:1 chats it is the assistant.
        """
        scene = self.session.is_scene()
        if speaker is None:
            box_class = "narrator-box" if scene else "assistant-box"
            body_class = "assistant-msg"
        else:
            box_class = "persona-box"
            body_class = "persona-msg"
        label = self._speaker_label(speaker)
        return Vertical(
            Static(label, classes="speaker-title"),
            Markdown(content, classes=body_class),
            classes=f"speaker-box {box_class}",
        )

    def _speaker_label(self, speaker: str | None) -> str:
        if speaker is None:
            return "Narrator" if self.session.is_scene() else "Assistant"
        return self._persona_name(speaker)

    def _widgets_for_message(
        self, message: Message, results: dict[str, tuple[str | None, str, list[ToolEvent]]]
    ) -> list[Widget]:
        """Transcript widgets for one persisted message (empty if not shown).

        Assistant tool calls pair with their ``role="tool"`` result messages
        via tool_call_id, reconstructing the same expandable entries the live
        stream produced. Speaker-attributed results (scene triggers) render
        the persona's own tool entries (from persisted metadata) and then the
        persona's block after the trigger entry, exactly like live.
        """
        if message.role == "user":
            if message.content:
                return [Markdown(f"**You:**\n{message.content}", classes="user-msg")]
            return []
        if message.role == "assistant":
            widgets: list[Widget] = []
            if message.content:
                widgets.append(self._build_speaker_box(None, message.content))
            for call in message.tool_calls or []:
                speaker, result, tool_events = results.get(call.id, (None, "", []))
                # The utterance is the result, so the collapsed entry carries
                # arguments only; the speech renders as the persona's block.
                widgets.append(
                    self._tool_entry(call.name, call.arguments, "" if speaker else result)
                )
                for tool_event in tool_events:
                    widgets.append(
                        self._tool_entry(
                            tool_event.name,
                            tool_event.arguments,
                            tool_event.result,
                            speaker=speaker,
                        )
                    )
                if speaker is not None:
                    widgets.extend(self._persona_widgets(speaker, result))
            return widgets
        return []

    def _persona_widgets(self, persona_id: str, content: str) -> list[Widget]:
        """Transcript widgets for one speaker-attributed trigger result."""
        name = self._persona_name(persona_id)
        text = content.strip()
        if text.lower() == SILENCE_MARKER:
            return [Markdown(f"**{name}** stays silent.", classes="system-msg")]
        if not text:
            return []
        return [self._build_speaker_box(persona_id, text)]

    def _persona_name(self, persona_id: str) -> str:
        """Display name for a persona id, falling back to the id itself."""
        persona = self.session.persona_by_id(persona_id)
        if persona is not None:
            return persona.name
        return persona_id

    def _tool_entry(
        self,
        name: str,
        arguments: str,
        result: str,
        *,
        speaker: str | None = None,
    ) -> Collapsible:
        """Collapsed-by-default transcript entry for one tool call.

        Shared by the live stream (``ToolActivity``) and history reload so
        both render identically. Expansion is user-driven; the title carries
        a human-readable summary where we know the tool, prefixed with the
        persona's name when the call came from a persona round.
        """
        base_title = TOOL_SUMMARY_TITLES.get(name, f"Used tool: {name}")
        title = (
            f"{self._persona_name(speaker)}: {base_title}"
            if speaker is not None
            else base_title
        )
        body = Static(_tool_entry_body(name, arguments, result), classes="tool-body")
        entry = Collapsible(
            body,
            title=title,
            collapsed=True,
            classes="tool-container extra-info",
        )
        entry.display = self._show_extra_info
        return entry

    # -- scrolling helpers ----------------------------------------------------

    @staticmethod
    def _at_bottom(box: VerticalScroll) -> bool:
        return box.scroll_y + 7 >= box.max_scroll_y

    async def _mount_scrolled(self, widget: Markdown | Collapsible) -> None:
        box = self.query_one("#chat-container", VerticalScroll)
        at_bottom = self._at_bottom(box)
        await box.mount(widget)
        if at_bottom:
            box.scroll_end(animate=False)

    async def _add_system_message(self, text: str) -> None:
        await self._mount_scrolled(Markdown(text, classes="system-msg"))

    # -- sending --------------------------------------------------------------

    async def action_submit_prompt(self) -> None:
        input_widget = self.query_one("#user-input", TextArea)
        text = input_widget.text.strip()
        if not text:
            return
        self._cancel_auto_continue()
        if self._generating:
            if isinstance(self.engine, SceneEngine):
                # Butt in: the queued message is shown immediately and
                # becomes the Narrator's next input when the current persona
                # finishes (guaranteed, no exceptions).
                input_widget.clear()
                self.engine.queue_message(text)
                await self._mount_scrolled(
                    Markdown(
                        f"**You:**\n{text}\n*(queued - the Narrator responds next)*",
                        classes="user-msg",
                    )
                )
            return
        input_widget.clear()
        self._pending_text = text
        self._user_md = Markdown(f"**You:**\n{text}", classes="user-msg")
        await self._mount_scrolled(self._user_md)
        self._set_generating(True)
        self._set_activity(None, "thinking")
        self._worker = self.run_turn(text)

    @work(exclusive=True)
    async def run_turn(self, text: str) -> None:
        completed = False
        try:
            await self.engine.send(text, self._on_event)
            completed = True
        except asyncio.CancelledError:
            await self._handle_interrupt()
            raise
        except LLMError as error:
            await self._add_system_message(f"Error: {error}")
        except Exception as error:  # pragma: no cover - unexpected engine faults
            await self._add_system_message(f"Unexpected error: {error}")
        finally:
            self._end_turn(schedule_auto_continue=completed)

    @work(exclusive=True)
    async def run_auto_continue(self) -> None:
        completed = False
        try:
            await self.engine.continue_turn(self._on_event)
            completed = True
        except asyncio.CancelledError:
            await self._handle_interrupt()
            raise
        except LLMError as error:
            await self._add_system_message(f"Error: {error}")
        except Exception as error:  # pragma: no cover - unexpected engine faults
            await self._add_system_message(f"Unexpected error: {error}")
        finally:
            self._end_turn(schedule_auto_continue=completed)

    @work(exclusive=True)
    async def run_opening(self) -> None:
        completed = False
        try:
            await self.engine.opening_turn(self._on_event)
            completed = True
        except asyncio.CancelledError:
            await self._handle_interrupt()
            raise
        except LLMError as error:
            await self._add_system_message(f"Error: {error}")
        except Exception as error:  # pragma: no cover - unexpected engine faults
            await self._add_system_message(f"Unexpected error: {error}")
        finally:
            self._end_turn(schedule_auto_continue=completed)

    def _start_opening(self) -> None:
        """Begin the AI-speaks-first opening turn of a brand-new chat.

        Runs once on mount for an empty session; the opening message is
        persisted like any other turn output by ``_end_turn``.
        """
        self._cancel_auto_continue()
        self._set_generating(True)
        self._set_activity(None, "opening")
        self._worker = self.run_opening()

    async def _on_event(self, event: EngineEvent) -> None:
        if isinstance(event, ReasoningDelta | ContentDelta):
            await self._switch_speaker_block(event.speaker)
            if isinstance(event, ReasoningDelta):
                self._set_activity(event.speaker, "thinking")
                self._reasoning_buf += event.text
                await self._ensure_reasoning_widget()
            else:
                self._set_activity(event.speaker, "responding")
                self._content_buf += event.text
                await self._ensure_content_widget()
            await self._maybe_flush()
        elif isinstance(event, ToolActivity):
            await self._flush_stream()
            self._reset_round()
            self._set_activity(event.speaker, "noting down")
            await self._mount_scrolled(
                self._tool_entry(
                    event.name,
                    event.arguments,
                    event.result,
                    speaker=event.speaker,
                )
            )
        elif isinstance(event, MemorySaved):
            self._set_activity(None, "noting down")
            await self._add_system_message(f"Memory saved: {event.content}")
        elif isinstance(event, PersonaRefused):
            await self._flush_stream()
            self._reset_round()
            await self._add_system_message(f"**{event.name}** stays silent.")
        elif isinstance(event, TurnDone):
            await self._flush_stream()
            self._reset_round()

    # -- streaming widgets ----------------------------------------------------

    async def _switch_speaker_block(self, speaker: str | None) -> None:
        """Close the current streaming block when the speaker changes.

        In Scene mode deltas alternate between the Narrator (``None``) and
        persona ids; each speaker gets its own transcript block. In 1:1
        chats every delta carries ``None`` and one block stays open.
        """
        if speaker == self._stream_speaker:
            return
        if self._content_md is not None or self._reasoning_md is not None:
            await self._flush_stream()
            self._reset_round()
        self._stream_speaker = speaker

    async def _ensure_reasoning_widget(self) -> None:
        if self._reasoning_md is not None:
            return
        reasoning = Markdown("", classes="reasoning-msg")
        container = Collapsible(
            reasoning,
            title="Thinking",
            collapsed=True,
            classes="thinking-container extra-info",
        )
        container.display = self._show_extra_info
        self._reasoning_md = reasoning
        self._reasoning_box = container
        await self._mount_scrolled(container)

    async def _ensure_content_widget(self) -> None:
        if self._content_md is not None:
            return
        box = self._build_speaker_box(self._stream_speaker, "")
        await self._mount_scrolled(box)
        self._content_box = box
        self._content_md = box.query_one(Markdown, Markdown)

    async def _maybe_flush(self) -> None:
        now = time.monotonic()
        if now - self._last_flush >= FLUSH_INTERVAL:
            await self._flush_stream()

    async def _flush_stream(self) -> None:
        box = self.query_one("#chat-container", VerticalScroll)
        at_bottom = self._at_bottom(box)
        if self._reasoning_md is not None and self._reasoning_buf:
            await self._reasoning_md.update(self._reasoning_buf)
        if self._content_md is not None and self._content_buf:
            await self._content_md.update(self._content_buf)
        self._last_flush = time.monotonic()
        if at_bottom:
            box.scroll_end(animate=False)

    def _reset_round(self) -> None:
        """Start a fresh streaming round (after a tool call or turn end)."""
        self._content_buf = ""
        self._reasoning_buf = ""
        self._content_md = None
        self._content_box = None
        self._reasoning_md = None
        self._reasoning_box = None
        self._stream_speaker = None

    # -- interruption and completion -------------------------------------------

    async def _handle_interrupt(self) -> None:
        self._cancel_auto_continue()
        # The engine truncated the session; keep the UI in sync.
        if self._content_box is not None:
            await self._content_box.remove()
        elif self._content_md is not None:
            await self._content_md.remove()
        if self._reasoning_box is not None:
            await self._reasoning_box.remove()
        if self._user_md is not None:
            await self._user_md.remove()
        self._reset_round()
        self._user_md = None
        if self._pending_text:
            self.query_one("#user-input", TextArea).load_text(self._pending_text)
        self._pending_text = ""
        await self._add_system_message("Generation interrupted.")

    def _end_turn(self, *, schedule_auto_continue: bool = True) -> None:
        self._pending_text = ""
        self._reset_round()
        self._user_md = None
        self._clear_activity()
        self._set_generating(False)
        # Keep the conversation safe on disk even if the user forgets to save.
        self._save_chat(silent=True)
        if schedule_auto_continue:
            self._schedule_auto_continue()

    # -- auto-continue ----------------------------------------------------------

    def _auto_continue_enabled(self) -> bool:
        settings = getattr(self.app, "settings", None)
        return bool(getattr(settings, "auto_continue", False))

    def _cancel_auto_continue(self) -> None:
        timer = self._auto_continue_timer
        self._auto_continue_timer = None
        if timer is not None:
            timer.stop()

    def _schedule_auto_continue(self) -> None:
        self._cancel_auto_continue()
        if self._generating or not self._auto_continue_enabled():
            return
        delay = parse_auto_continue_delay(
            getattr(self.app.settings, "auto_continue_delay", 30.0)
        )
        self._auto_continue_timer = self.set_timer(
            delay, self._trigger_auto_continue
        )

    async def _trigger_auto_continue(self) -> None:
        self._auto_continue_timer = None
        if self._generating or not self._auto_continue_enabled():
            return
        if self.app.screen is not self:
            return
        input_widget = self.query_one("#user-input", TextArea)
        if input_widget.text.strip():
            return
        if not self.session.messages:
            return
        self._set_generating(True)
        self._set_activity(None, "continuing")
        self._worker = self.run_auto_continue()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id == "user-input" and event.text_area.text.strip():
            self._cancel_auto_continue()

    # -- activity indicator -----------------------------------------------------

    def _set_activity(self, speaker: str | None, activity: str) -> None:
        """Show the live actor/activity line at the bottom of the chat."""
        indicator = self.query_one("#activity-indicator", Static)
        indicator.update(f"{self._speaker_label(speaker)} is {activity}...")
        if not indicator.display:
            indicator.display = True
            box = self.query_one("#chat-container", VerticalScroll)
            if self._at_bottom(box):
                box.scroll_end(animate=False)

    def _clear_activity(self) -> None:
        indicator = self.query_one("#activity-indicator", Static)
        indicator.update("")
        indicator.display = False

    # -- extra-info visibility --------------------------------------------------

    def _toggle_extra_info(self) -> None:
        self._show_extra_info = not self._show_extra_info
        for widget in self.query(".extra-info"):
            widget.display = self._show_extra_info
        button = self.query_one("#toggle-extra-info", Button)
        button.label = "Hide extra" if self._show_extra_info else "Show extra"

    def _set_generating(self, generating: bool) -> None:
        # Single source of truth for the flag: the butt-in guard in
        # action_submit_prompt and the Stop button both rely on it.
        self._generating = generating
        scene_butt_in = generating and isinstance(self.engine, SceneEngine)
        send_button = self.query_one("#send-btn", Button)
        send_button.disabled = generating and not scene_butt_in
        send_button.label = "Queue" if scene_butt_in else "Send"
        self.query_one("#stop-btn", Button).disabled = not generating
        self._sync_rewind_button()
        if not generating:
            self.query_one("#user-input", TextArea).focus()

    def _sync_rewind_button(self) -> None:
        button = self.query_one("#rewind-chat", Button)
        button.disabled = self._generating or not transcript_entries(
            self.session.messages
        )

    def action_stop_generation(self) -> None:
        self._cancel_auto_continue()
        worker = self._worker
        if worker is None or worker.is_finished:
            return
        if isinstance(self.engine, SceneEngine):
            # Graceful in-world stop: the engine notices between streamed
            # events, keeps the partial output, records the interruption
            # fact, and ends the turn itself (no rollback).
            self.engine.stop()
            return
        worker.cancel()

    # -- buttons ----------------------------------------------------------------

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "send-btn":
            await self.action_submit_prompt()
        elif button_id == "stop-btn":
            self.action_stop_generation()
        elif button_id == "save-chat":
            self._save_chat()
        elif button_id == "rewind-chat":
            if not self._generating and transcript_entries(self.session.messages):
                self.app.push_screen(RewindScreen(self.session, self))
        elif button_id == "toggle-extra-info":
            self._toggle_extra_info()
        elif button_id == "back-menu":
            await self._leave_to_menu()

    # -- rewind / fork ----------------------------------------------------------

    async def apply_rewind(self, target_index: int) -> None:
        """Destructively rewind this chat and refresh the transcript."""
        self._cancel_auto_continue()
        if self._generating:
            self.app.notify(
                "Stop generation before rewinding.", severity="warning"
            )
            return
        try:
            result = self.session.truncate_at(target_index)
        except ValueError as error:
            self.app.notify(str(error), severity="error")
            return
        self._reset_round()
        self._user_md = None
        await self._rerender_history()
        if result.restored_user_text is not None:
            input_widget = self.query_one("#user-input", TextArea)
            input_widget.load_text(result.restored_user_text)
            input_widget.focus()
        self._sync_rewind_button()
        self._save_chat(silent=True)
        self.app.notify(
            f"Rewound: {result.removed_messages} message(s) removed",
            severity="information",
        )

    async def apply_fork(self, target_index: int) -> None:
        """Create a new chat from *target_index* and open it."""
        self._cancel_auto_continue()
        if self._generating:
            self.app.notify(
                "Stop generation before forking.", severity="warning"
            )
            return
        if not self._save_chat(silent=True):
            return
        taken_titles = [chat.title for chat in self.app.storage.list_chats()]
        try:
            fork, result = self.session.fork_at(
                target_index, taken_titles=taken_titles
            )
        except ValueError as error:
            self.app.notify(str(error), severity="error")
            return
        try:
            self.app.storage.save(fork)
        except OSError as error:
            self.app.notify(
                f"Could not save forked chat: {error}", severity="error"
            )
            return
        settings = self.app.settings
        client = OpenAICompatibleClient(
            settings.normalized_endpoint(), settings.model, settings.api_key
        )
        engine = create_engine(client, fork, settings)
        self.app.notify(
            f"Forked chat saved as '{fork.title}'", severity="information"
        )
        self.app.switch_screen(
            ChatScreen(
                fork,
                engine,
                initial_input=result.restored_user_text or "",
            )
        )

    async def _leave_to_menu(self) -> None:
        self._cancel_auto_continue()
        worker = self._worker
        if worker is not None and not worker.is_finished:
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass
        self._save_chat(silent=True)
        self.app.pop_screen()

    def _save_chat(self, silent: bool = False) -> bool:
        title = self.query_one("#chat-title", Input).value.strip() or "Untitled chat"
        self.session.title = title
        try:
            path = self.app.storage.save(self.session)
        except OSError as error:
            self.app.notify(f"Could not save chat: {error}", severity="error")
            return False
        if not silent:
            self.app.notify(
                f"Saved to {paths.shorten_path(path)}", severity="information"
            )
        return True