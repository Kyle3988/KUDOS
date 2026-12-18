"""Chat screen: transcript, streaming reply display, and turn control."""

from __future__ import annotations

import asyncio
import json
import time

from textual import work
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Button, Collapsible, Footer, Header, Input, Markdown, Static, TextArea
from textual.worker import Worker

from kudos.core.engine import ChatEngine, EngineEvent
from kudos.core.session import ChatSession, Message
from kudos.llm.client import LLMError
from kudos.llm.events import (
    ContentDelta,
    MemorySaved,
    ReasoningDelta,
    ToolActivity,
    TurnDone,
)

# How often (seconds) streaming buffers are flushed into widgets.
FLUSH_INTERVAL = 0.2

# Human-readable collapsed titles for known tools; any other (present or
# future) tool falls back to "Used tool: <name>".
TOOL_SUMMARY_TITLES = {
    "note_character": "Character note recorded",
    "save_memory": "Memory saved",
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
    #chat-container {
        height: 1fr;
        width: 100%;
        padding: 1 2;
        scrollbar-size: 1 1;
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
    .assistant-msg {
        width: 100%;
        padding: 1 2;
        margin-bottom: 1;
        background: $panel;
        border-left: solid $primary;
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

    def __init__(self, session: ChatSession, engine: ChatEngine):
        super().__init__()
        self.session = session
        self.engine = engine
        self._worker: Worker | None = None
        self._generating = False
        # Streaming state for the current tool-round.
        self._content_buf = ""
        self._reasoning_buf = ""
        self._content_md: Markdown | None = None
        self._reasoning_md: Markdown | None = None
        self._reasoning_box: Collapsible | None = None
        self._user_md: Markdown | None = None
        self._pending_text = ""
        self._last_flush = 0.0

    # -- layout -------------------------------------------------------------

    def compose(self):
        yield Header(show_clock=True)
        with Horizontal(id="chat-header"):
            yield Input(value=self.session.title, id="chat-title")
            yield Button("Save", variant="success", id="save-chat")
            yield Button("Menu", id="back-menu")
        with VerticalScroll(id="chat-container"):
            pass
        with Horizontal(id="input-container"):
            yield TextArea(id="user-input")
            yield Button("Send", variant="primary", id="send-btn")
            yield Button("Stop", variant="error", id="stop-btn", disabled=True)
        yield Footer()

    async def on_mount(self) -> None:
        await self._render_history()
        self.query_one("#user-input", TextArea).focus()

    async def on_unmount(self) -> None:
        await self.engine.client.aclose()

    async def _render_history(self) -> None:
        box = self.query_one("#chat-container", VerticalScroll)
        results = self._tool_results_by_call_id()
        for message in self.session.messages:
            for widget in self._widgets_for_message(message, results):
                await box.mount(widget)

    def _tool_results_by_call_id(self) -> dict[str, str]:
        """Map tool_call_id -> result content so reloaded calls show results."""
        return {
            message.tool_call_id: message.content
            for message in self.session.messages
            if message.role == "tool" and message.tool_call_id
        }

    def _widgets_for_message(
        self, message: Message, results: dict[str, str]
    ) -> list[Widget]:
        """Transcript widgets for one persisted message (empty if not shown).

        Assistant tool calls pair with their ``role="tool"`` result messages
        via tool_call_id, reconstructing the same expandable entries the live
        stream produced.
        """
        if message.role == "user":
            if message.content:
                return [Markdown(f"**You:**\n{message.content}", classes="user-msg")]
            return []
        if message.role == "assistant":
            widgets: list[Widget] = []
            if message.content:
                widgets.append(Markdown(message.content, classes="assistant-msg"))
            for call in message.tool_calls or []:
                widgets.append(
                    self._tool_entry(call.name, call.arguments, results.get(call.id, ""))
                )
            return widgets
        return []

    def _tool_entry(self, name: str, arguments: str, result: str) -> Collapsible:
        """Collapsed-by-default transcript entry for one tool call.

        Shared by the live stream (``ToolActivity``) and history reload so
        both render identically. Expansion is user-driven; the title carries
        a human-readable summary where we know the tool.
        """
        title = TOOL_SUMMARY_TITLES.get(name, f"Used tool: {name}")
        body = Static(_tool_entry_body(name, arguments, result), classes="tool-body")
        return Collapsible(body, title=title, collapsed=True, classes="tool-container")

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
        if self._generating:
            return
        input_widget = self.query_one("#user-input", TextArea)
        text = input_widget.text.strip()
        if not text:
            return
        input_widget.clear()
        self._pending_text = text
        self._user_md = Markdown(f"**You:**\n{text}", classes="user-msg")
        await self._mount_scrolled(self._user_md)
        self._set_generating(True)
        self._worker = self.run_turn(text)

    @work(exclusive=True)
    async def run_turn(self, text: str) -> None:
        try:
            await self.engine.send(text, self._on_event)
        except asyncio.CancelledError:
            await self._handle_interrupt()
            raise
        except LLMError as error:
            await self._add_system_message(f"Error: {error}")
        except Exception as error:  # pragma: no cover - unexpected engine faults
            await self._add_system_message(f"Unexpected error: {error}")
        finally:
            self._end_turn()

    async def _on_event(self, event: EngineEvent) -> None:
        if isinstance(event, ReasoningDelta):
            self._reasoning_buf += event.text
            await self._ensure_reasoning_widget()
            await self._maybe_flush()
        elif isinstance(event, ContentDelta):
            self._content_buf += event.text
            await self._ensure_content_widget()
            await self._maybe_flush()
        elif isinstance(event, ToolActivity):
            await self._flush_stream()
            self._reset_round()
            await self._mount_scrolled(
                self._tool_entry(event.name, event.arguments, event.result)
            )
        elif isinstance(event, MemorySaved):
            await self._add_system_message(f"Memory saved: {event.content}")
        elif isinstance(event, TurnDone):
            await self._flush_stream()
            self._reset_round()

    # -- streaming widgets ----------------------------------------------------

    async def _ensure_reasoning_widget(self) -> None:
        if self._reasoning_md is not None:
            return
        reasoning = Markdown("", classes="reasoning-msg")
        container = Collapsible(
            reasoning, title="Thinking", collapsed=True, classes="thinking-container"
        )
        self._reasoning_md = reasoning
        self._reasoning_box = container
        await self._mount_scrolled(container)

    async def _ensure_content_widget(self) -> None:
        if self._content_md is not None:
            return
        self._content_md = Markdown("", classes="assistant-msg")
        await self._mount_scrolled(self._content_md)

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
        self._reasoning_md = None
        self._reasoning_box = None

    # -- interruption and completion -------------------------------------------

    async def _handle_interrupt(self) -> None:
        # The engine truncated the session; keep the UI in sync.
        if self._content_md is not None:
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

    def _end_turn(self) -> None:
        self._generating = False
        self._pending_text = ""
        self._reset_round()
        self._user_md = None
        self._set_generating(False)
        # Keep the conversation safe on disk even if the user forgets to save.
        self._save_chat(silent=True)

    def _set_generating(self, generating: bool) -> None:
        self.query_one("#send-btn", Button).disabled = generating
        self.query_one("#stop-btn", Button).disabled = not generating
        if not generating:
            self.query_one("#user-input", TextArea).focus()

    def action_stop_generation(self) -> None:
        if self._worker is not None and not self._worker.is_finished:
            self._worker.cancel()

    # -- buttons ----------------------------------------------------------------

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "send-btn":
            await self.action_submit_prompt()
        elif button_id == "stop-btn":
            self.action_stop_generation()
        elif button_id == "save-chat":
            self._save_chat()
        elif button_id == "back-menu":
            await self._leave_to_menu()

    async def _leave_to_menu(self) -> None:
        worker = self._worker
        if worker is not None and not worker.is_finished:
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass
        self._save_chat(silent=True)
        self.app.pop_screen()

    def _save_chat(self, silent: bool = False) -> None:
        title = self.query_one("#chat-title", Input).value.strip() or "Untitled chat"
        self.session.title = title
        try:
            path = self.app.storage.save(self.session)
        except OSError as error:
            self.app.notify(f"Could not save chat: {error}", severity="error")
            return
        if not silent:
            self.app.notify(f"Saved to saved chats/{path.name}", severity="information")