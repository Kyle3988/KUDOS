# Changelog

All notable changes to KUDOS are documented here. Versions follow SemVer;
each entry links to its dated plan file in `meta/plans/`.

## v0.1.2 — 2026-12-18

Bug fix release.

- Fixed crash when deleting a saved chat from the main menu: after the
  saved-chats table was cleared and repopulated, `_selected_chat_id()` called
  `DataTable.coordinate_to_cell_key()` on a cursor coordinate with no cell
  (`CellDoesNotExist`), most visibly when deleting the last remaining chat.
  The method now guards for an empty table / invalid cursor coordinate and
  returns `None`, so **Continue** / **Delete** disable cleanly. The deletion
  itself always succeeded on disk; this was a display-state bug.
- Added headless regression tests for deleting the last chat and for deleting
  one of several chats.
- Plan: [meta/plans/2026-12-17_v0.1.2-delete-chat-empty-table-crash.md](plans/2026-12-17_v0.1.2-delete-chat-empty-table-crash.md)

## v0.1.1 — 2026-12-17

Bug fix release.

- Fixed crash when starting a new chat: `SetupScreen` used `push_screen` +
  `pop_screen` in the same frame, which popped the just-pushed ChatScreen and
  tore down its Header mid-mount (`NoMatches` on `HeaderTitle`). Replaced with
  `switch_screen`.
- Added regression test driving the real New chat → Start → Back flow.
- Planned (not yet implemented): saved user prompts + Settings prompt dropdown
  → [meta/plans/2026-12-17_v0.2.0-saved-system-prompts.md](plans/2026-12-17_v0.2.0-saved-system-prompts.md)
- Plan: [meta/plans/2026-12-17_v0.1.1-setup-start-crash-fix.md](plans/2026-12-17_v0.1.1-setup-start-crash-fix.md)

## v0.1.0 — 2026-12-17

Initial release: complete recode of KUNO as KUDOS.

- Modern Textual (>= 8) TUI: menu, chat setup, chat, and settings screens.
- OpenAI-compatible endpoint support (Ollama, LM Studio, vLLM, remote APIs) via
  `httpx` SSE streaming; no vendor SDKs.
- Native model reasoning surfaced per assistant turn (defensive extraction from
  `reasoning` / `reasoning_content` / `thinking` delta fields).
- Tools: `note_character` (character notes) and `save_memory` (long-term memory),
  replacing KUNO's separate character-development agent prompt.
- Automatic background summarization of old messages into long-term memory.
- JSON chat storage with atomic writes, explicit Save button, Ctrl+Enter send,
  Ctrl+S stop.
- Bundled presets: Kudos default, Dungeon Master, Spaceship AI, Potato Consultant.
- Plan: [meta/plans/2026-12-17_v0.1.0-kudos-recode.md](plans/2026-12-17_v0.1.0-kudos-recode.md)