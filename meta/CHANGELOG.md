# Changelog

All notable changes to KUDOS are documented here. Versions follow SemVer;
each entry links to its dated plan file in `meta/plans/`.

## v0.3.0 — 2026-12-18

Feature release: expandable tool-call details in the transcript.

- Every tool call now renders as a collapsed-by-default `Collapsible`
  entry with a human-readable summary title (`Character note recorded`,
  `Memory saved`); unknown/future tools fall back to `Used tool: <name>`,
  so new tools get an entry automatically.
- Expanding an entry shows the exact tool name, the arguments the model
  supplied (pretty-printed key/value lines; raw text when arguments are not
  valid JSON), and the result message including errors.
- Live and reload parity: one shared rendering helper (`_tool_entry`) backs
  both the streaming path (`ToolActivity`) and history reload, where each
  assistant `ToolCall` is paired with its `role="tool"` message via
  `tool_call_id`. The old flat lines (`→ name: detail` live,
  `Kudos used tool: …` on reload) are gone.
- `ToolActivity` now carries the full call payload (`call_id`, `arguments`,
  `result`); its legacy `detail` field is removed. Disk format, tool
  schemas, and execution are unchanged.
- Tests: engine tests for the new payload and error/unknown-tool results;
  UI tests for live rendering, expanded contents, reload parity, the
  generic fallback, and malformed-argument display. Full suite green.
- Plan: [meta/plans/2026-12-17_v0.3.0-expandable-tool-calls.md](plans/2026-12-17_v0.3.0-expandable-tool-calls.md)

## v0.2.0 — 2026-12-18

Feature release: user-managed system prompt library and prompt dropdowns.

- New `prompts/` directory at the project root (gitignored, alongside
  `saved chats/`) holding user-authored prompt files (`Name.md`). New module
  `kudos/core/prompts.py` mirrors `kudos/core/presets.py` (list / load / save
  / delete) with atomic writes and name sanitisation.
- Setup screen: the preset dropdown now lists bundled presets, then saved
  prompts, then `Custom`; choosing any of them loads its text into the
  editable prompt area. A new **Save as preset…** button saves the current
  prompt text into the library via a name dialog (Cancel/Escape included).
- Settings screen: the free-text "default system prompt" field is replaced by
  a dropdown (bundled + saved + `Custom (free text)`); the free-text area is
  only shown for the Custom option. The choice persists in `settings.json`
  as `default_prompt` (plus `default_prompt_text` for Custom).
- New chats now default to the **Kudos default** preset instead of the
  alphabetical-first preset ("Dungeon Master"). Existing chats' stored
  prompts are untouched.
- `settings.json` migration: a legacy non-empty `system_prompt` is migrated
  once to `default_prompt: "custom"` + `default_prompt_text`; empty legacy
  values fall back to the Kudos default.
- Tests: unit tests for `kudos/core/prompts.py` and config migration; UI
  tests for both dropdowns, the save-as-preset flow, and the new default.
- Plan: [meta/plans/2026-12-17_v0.2.0-saved-system-prompts.md](plans/2026-12-17_v0.2.0-saved-system-prompts.md)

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