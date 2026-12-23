# Changelog

All notable changes to KUDOS are documented here. Versions follow SemVer;
each entry links to its dated plan file in `meta/plans/`.

## v2.2.0 — 2026-12-23

Feature release: an optional "AI speaks first" opening for new chats.

- Added **AI speaks first**, off by default per template: the Scene editor's
  new Opening section (both 1:1 and Scene modes) has an enable switch and an
  opening field. With the field empty, a new chat starts with an AI-generated
  opening turn (`ChatEngine.opening_turn()`, overridden by `SceneEngine` so
  the Narrator can set the stage and create/trigger personas) via an ephemeral
  system-prompt instruction and no fake user message. With the field filled,
  that exact text becomes the first AI message verbatim, with no LLM call.
- The opening runs once at chat start only (resumed and forked chats never
  re-trigger it), persists like any message, and is rewindable. Stopping a
  generated 1:1 opening rolls the session back to empty; the Scene opening
  stop stays graceful (partial output kept, interruption fact recorded) and
  Scene butt-ins (Queue) remain available during it.
- `ChatTemplate` gained `ai_opens` / `opening_prompt` fields that round-trip
  through `templates.json`; `TEMPLATES_VERSION` stays 1 and files saved before
  this release (or with malformed values) load defensively with the feature
  off. Bundled presets keep the feature off and stay read-only.
- Added template round-trip/defensive-loading tests, engine opening-turn tests
  (1:1 and Scene, including cancellation rollback), and UI tests for the editor
  flow, verbatim/generated setup starts, mount-trigger guard, and interruption.
  Updated the scene-editor layout regression test for the new section.
- Plan: [meta/plans/2026-12-23_v2.2.0-ai-speaks-first-opening.md](plans/2026-12-23_v2.2.0-ai-speaks-first-opening.md)

## v2.1.0 — 2026-12-22

Feature release: optional idle auto-continue and a Scene butt-in regression fix.

- Added optional **auto-continue**: off by default, configured in **Settings**
  with an enable switch and a delay in seconds (default `30`). After a
  completed turn, if the user stays silent for the delay, KUDOS runs another
  turn on its own (Assistant in 1:1 chats, Narrator in Scene chats) via the new
  UI-free `ChatEngine.continue_turn()`, which injects an ephemeral continuation
  instruction into the system prompt without adding a fake user message to the
  transcript. Typing, sending, Stop, errors/interrupts, rewind/fork, leaving,
  or unmounting cancels the pending timer.
- Fixed Scene butt-ins while generating: the chat-screen Send button is no
  longer disabled during a Scene turn; it is relabeled **Queue** and clicking
  it queues the message for the Narrator's next round (matching `Ctrl+Enter`).
  1:1 chats still disable Send while generating.
- Added config validation for `auto_continue` / `auto_continue_delay`, Settings
  UI tests, engine continuation tests (1:1 and Scene), auto-continue timer
  tests, and a click-driven Scene butt-in test.
- Plan: [meta/plans/2026-12-22_v2.1.0-auto-continue-and-scene-butt-in.md](plans/2026-12-22_v2.1.0-auto-continue-and-scene-butt-in.md)

## v2.0.0 — 2026-12-21

Major release: automated Linux/Windows builds, README overhaul, MIT license,
and public-launch project files.

- Added GitHub Actions workflow (`.github/workflows/build.yml`) that runs
  `pytest` on every push/PR and builds PyInstaller onefile binaries for Linux
  (`ubuntu-22.04`, glibc 2.35+) and Windows (`windows-latest`) on pushes to
  `main` and `v*` tags.
- Pushes to `main` refresh a rolling prerelease tagged `dev-latest` with
  `kudos-<version>-linux-x86_64.tar.gz`,
  `kudos-<version>-windows-x86_64.zip`, and per-platform
  `SHA256SUMS-<platform>` files, so builds are downloadable without a GitHub
  login. Version tags verify `vX.Y.Z == __version__` and publish a GitHub
  Release with notes extracted from this changelog.
- Added `packaging/kudos.spec` (bundles `kudos/presets/*.md` and Textual data),
  `packaging/constraints.txt` (pinned textual 8.2.8, httpx 0.28.1,
  pyinstaller 6.16.0), and `packaging/README.md`.
- Added `--version` / `--help` handling and a `main()` entry point to
  `kudos/__main__.py`; `main.py` now delegates to it. CI smoke-tests frozen
  binaries with `kudos --version`.
- Changed the default model (`DEFAULT_MODEL`) and setup-screen placeholder from
  `qwen3:8b` to `gemma4-64k`, matching the new Ollama quick start.
- Rewrote the README: prominent AI disclosure, build-status/release badges,
  "Run it" download instructions, Ollama quick start with a `Modelfile`
  creating `gemma4-64k` at `num_ctx 65536`, "Build locally" (renamed from
  "Install & run"), an illustrated "What can it do?" explaining Narrator,
  Assistant, and personas with screenshots in `screenshots/`, a Settings
  "what influences what" section, and a known-limitations section.
- Tool-call entries and Thinking blocks are now hidden by default when a chat
  opens (the header button starts as **Show extra**); click it to reveal them.
- Added public-launch files: MIT `LICENSE`, `SECURITY.md`, `CONTRIBUTING.md`,
  issue templates + PR template, Dependabot config, `pyproject.toml` (dynamic
  version, `kudos` console script, preset package data), and `.gitattributes`.
- Added CLI tests for `--version` and `--help`.
- Removed the duplicate "Memory saved: ..." system notice shown above
  `create_entry`/`edit_entry` tool blocks; entry writes are now reported only
  through the expandable tool-call entry. Background auto-summary memories
  keep their notice.
- Converted the bundled `Dungeon Master` preset to Scene mode with no
  pregenerated personas; its prompt now frames the Dungeon Master as the
  Narrator who creates and triggers NPC personas dynamically and tracks
  continuity with the shared entry tools.
- Refreshed all bundled preset prompts (`Kudos default`, `Midnight Diner`,
  `Potato Consultant`, `Spaceship AI`) to match the current entry and Scene
  tools, `character_note`/`memory` semantics, and narrator/persona boundaries;
  renamed the `Spaceship AI` persona from `KUN0` to `KUDOS`.
- Corrected the README Scene-mode list: the bundled Scene presets are
  `Midnight Diner` and `Dungeon Master` (`Spaceship AI` is a 1:1 chat preset).
- Plan: [meta/plans/2026-12-21_v2.0.0-ci-builds-readme-public.md](plans/2026-12-21_v2.0.0-ci-builds-readme-public.md)

## v1.9.0 — 2026-12-21

Feature release: rewind a chat to a specific message, or fork a new chat from
that point.

- Added a **Rewind** button in the chat header (disabled while generating and
  when there are no rewindable messages) opening a `RewindScreen` picker of
  visible transcript messages (user, Assistant/Narrator, and Scene persona
  utterances, excluding hidden tool plumbing).
- **Rewind** truncates the current chat in place with a two-step destructive
  confirmation, auto-saves immediately, and rebuilds the transcript widgets in
  place. **Fork here** creates a new saved chat with a fresh `chat_id`, unique
  `<title> (fork)` / `(fork 2)` title, and deep-copied mode/template/notes/
  memories/cast, saves it, and opens it in a new `ChatScreen` without touching
  the original.
- Selecting a user message removes it from the stored transcript and
  automatically restores its text into the input box (for both Rewind and
  Fork); selecting an assistant/Narrator/persona message keeps it as the final
  stored message and leaves the input empty.
- Added protocol-safe truncation (`safe_rewind_cut`, `ChatSession.truncate_at`,
  `ChatSession.fork_at`): cuts never split an assistant `tool_calls` message
  from its `tool` results (expanding back to the group start), orphan tool
  results are dropped, auto-summary memories whose `source_indices` intersect
  the removed tail are pruned, and surviving indices remain valid.
- Added `transcript_entries` / `TranscriptEntry` and `RewindResult`, kept
  durable character notes, persona stores/cast, and interruption facts intact,
  and guarded Rewind/Fork against running mid-generation.
- Added unit tests for the rewind/fork domain, protocol safety, user-message
  restore, memory pruning, engine context, fork isolation/dedup, and headless
  UI tests for picker/confirmation/cancel/rewind/fork/scene rendering. Full
  suite green (230 passed).
- Plan: [meta/plans/2026-12-21_v1.9.0-chat-rewind.md](plans/2026-12-21_v1.9.0-chat-rewind.md)

## v1.8.1 — 2026-12-21

Prompt/behaviour tuning: rebalance Scene mode so personas carry more of the
scene and the Narrator narrates less.

- Tightened the Narrator prompts (`DEFAULT_NARRATOR_PROMPT`,
  `NARRATOR_INSTRUCTIONS`) to forbid narrating persona dialogue, thoughts,
  feelings, or actions and to keep narration lean (world, setting, events,
  consequences). Narrator can trigger one or several personas per turn when
  the moment calls for it, letting them take beats instead of narrating for
  them.
- Made bare `trigger_persona` calls without `direction` the default. Direction
  is now reserved for plot-required information or story-driven influence and
  is explicitly discouraged in ordinary/interactive exchanges. Updated the
  `trigger_persona` tool schema and `direction` description to match.
- Gave personas more initiative in `PERSONA_INSTRUCTIONS`, loosened the beat
  length guidance from "one to three short sentences" to "usually one to four
  sentences" of dialogue and action, and replaced the no-direction cue with an
  explicit "[No direction given] React freely..." prompt.
- Updated Scene/tool tests for the new prompt and schema guidance. Full suite
  green (213 passed).
- Plan: [meta/plans/2026-12-21_v1.8.1-scene-narrator-persona-balance.md](plans/2026-12-21_v1.8.1-scene-narrator-persona-balance.md)

## v1.8.0 — 2026-12-20

Feature release: bundled Scene presets and the Midnight Diner preset.

- Bundled Markdown presets in `kudos/presets/` can declare an optional
  front-matter block (`mode: scene` and `persona: Name | Description` lines).
  `presets.py` parses it defensively into `Preset.mode` and `Preset.personas`;
  files without front matter remain 1:1 chat presets, and malformed, unclosed,
  non-Scene, or duplicate metadata falls back safely.
- `builtin_templates()` now preserves bundled mode and starting cast, so
  bundled Scene presets appear read-only in New Chat's template preview and in
  Settings > Scene editor, where Duplicate copies their mode and cast.
- Added the bundled **Midnight Diner** Scene preset: a rain-soaked late-night
  diner with a Narrator direction and a three-persona starting cast (June
  Calloway, Marcus Bell, Wren), using Scene mode's Narrator, cast, structured
  notes/memories, cast management, butt-ins, and graceful stop features.
- Updated tests for bundled Scene preset parsing, preview and start flow, and
  read-only editor duplication; full suite green (212 passed).
- Plan: [meta/plans/2026-12-20_v1.8.0-scene-preset.md](plans/2026-12-20_v1.8.0-scene-preset.md)

## v1.7.0 — 2026-12-20

Feature release: chat transcript extra-info toggle and live activity indicator.

- Added a **Hide extra / Show extra** button in the chat header next to
  Save/Menu. It hides or shows every Thinking/reasoning block and tool-call
  entry (Narrator/1:1 calls, `trigger_persona`, and persona note/memory
  entries) across history reload, live streaming, and widgets mounted while
  hidden. Main user/assistant/Narrator/persona speech and system notices stay
  visible; expansion state is preserved; visibility defaults to shown and is
  per screen (not persisted).
- Added a single activity indicator line at the bottom of the chat (between
  transcript and input) visible only while generating. It shows
  `<actor> is <activity>...` using event speaker attribution: persona display
  name when present, otherwise Narrator in Scene mode or Assistant in 1:1
  chats. Activities map to thinking (reasoning deltas), responding (content
  deltas), and noting down (tool activity / memory saves). It clears on
  completion, error, Stop/interruption, and leaving; stays independent of the
  extra-info toggle; and is never saved in the session.
- Added headless UI tests for history/live/mid-stream toggling, scene
  conversation visibility, indicator stage transitions, and Scene actor
  naming. Full suite green (208 passed).
- Plan: [meta/plans/2026-12-20_v1.7.0-chat-extra-info-toggle-activity-indicator.md](plans/2026-12-20_v1.7.0-chat-extra-info-toggle-activity-indicator.md)

## v1.6.1 — 2026-12-19

Bug fix release: the v1.6.0 Settings > Scene editor (template library) rendered
with squished, overlapping controls, truncated button labels, and a large empty
band in the middle of the form.

- Fixed row heights in `SceneEditorScreen`: rows containing inputs, selects, or
  buttons use `height: 3` so natural-height widgets fit their row instead of
  overflowing onto the row below (name input no longer overlaps the prompt
  label/box; persona inputs no longer overlap the remove row).
- Restored the standard bordered `Button` look (removed the borderless
  `height: 1; min-width: 0` overrides) so New, Duplicate, Delete, Add, Remove,
  Save, and Back render with full, untruncated labels; New/Duplicate/Delete
  moved to a dedicated actions row below the template select so three standard
  buttons fit an 80-column terminal.
- Dropped `compact=True` from the editor's selects so they render bordered
  like the rest of the app; the "Mode for new chats" label slot widened to 20
  so it no longer truncates and aligns with the mode select.
- Removed the dead band above Save/Back: the system-prompt textarea is now
  `height: 1fr; min-height: 5` and absorbs leftover vertical space; the
  persona list caps at 6 lines and the status line wraps instead of clipping.
- Added a layout regression test (rows fit their widgets, no overlaps, prompt
  absorbs slack) and a `click_in_view` test helper that scrolls below-the-fold
  controls into view and waits out Textual's 0.2s button press debounce so
  rapid consecutive clicks register. Full suite green (202 passed).
- Plan: [meta/plans/2026-12-19_v1.6.1-scene-editor-layout-fix.md](plans/2026-12-19_v1.6.1-scene-editor-layout-fix.md)

## v1.6.0 — 2026-12-19

Feature release: one library of named chat templates as the single place to
store and edit prompts, modes, and Scene casts.

- Added `kudos/core/templates.py`: `ChatTemplate` stores name, mode (1:1 or
  Scene), prompt, and Scene personas. User templates persist atomically to
  `<data>/templates.json` with defensive parsing; bundled presets from
  `kudos/presets/` are exposed as read-only 1:1 templates. Names are trimmed
  and whitespace-collapsed, must be unique case-insensitively, and cannot
  shadow bundled presets; 1:1 templates require a non-empty prompt, while
  Scene templates may leave it empty for the default Narrator prompt.
- Replaced Settings prompt/scene fields with `default_template`; legacy
  `default_prompt` and free-text/scene keys are mapped/ignored after migration.
  One-time startup migration imports legacy `prompts/*.md` and legacy
  custom/scene settings into templates and persists the selected default
  without ever deleting legacy files.
- Reworked New Chat (`SetupScreen`) to endpoint/model fields plus a template
  selector and read-only preview; removed the inline prompt editor, save-as-
  preset dialog, and scene summary. Starting a chat builds a 1:1 or Scene
  session from the selected template and stamps `preset_name`.
- Reworked **Settings > Scene editor** into the template library: list bundled
  and user templates and create, edit, rename, duplicate, or delete user
  templates, with bundled presets read-only and Duplicate creating an editable
  copy. Persona add/remove works in Scene mode; renames/deletes update
  `default_template` safely and fall back to `Kudos default`.
- Settings now selects the default template (no inline prompt textarea) and
  refreshes choices after visiting the editor.
- Added template storage/validation/migration/path tests and updated UI tests
  for the template flow. Full suite green (201 passed).
- Plan: [meta/plans/2026-12-19_v1.6.0-named-chat-templates.md](plans/2026-12-19_v1.6.0-named-chat-templates.md)

## v1.5.0 — 2026-12-19

Feature release: Scene-mode personas record and manage their own notes and
memories.

- Added `persona_tool_schemas()` exposing only the four structured-entry
  tools (`list_entries`, `create_entry`, `edit_entry`, `delete_entry`) in
  first-person form. Persona schemas remove `persona_id` and never include
  cast or Narrator tools; Narrator/1:1 schemas stay unchanged.
- Reworked `SceneEngine._persona_round` into a bounded persona tool loop
  (`MAX_PERSONA_TOOL_ROUNDS = 3`, plus a final toolless round) that feeds tool
  results back to the persona until it produces a visible reply or `[silent]`.
  Malformed JSON, unknown/unavailable tools, invalid kinds, missing titles or
  content, duplicate titles, duplicate content, and missing entries return
  clear `Error:` tool results without crashing.
- Persona tool effects are strictly bound to the active persona's own stores:
  any supplied `persona_id` is ignored (including another persona's id or an
  unknown id), so a persona can never write to another persona or chat-level
  notes/memories. Persona-owned saves do not emit `MemorySaved`; mutations
  touch the session.
- Added `ToolEvent` metadata persisted only on `trigger_persona` result
  messages (`Message.tool_events`, serialized when non-empty, excluded from
  `to_api_message()`), keeping internal persona tool protocol out of the
  Narrator's history while reconstructing the same transcript entries on
  reload. Legacy chats load unchanged.
- Added optional `ToolActivity.speaker`; live and reloaded UI entries render
  persona tool calls with attributed titles (e.g. `Kevin: Entry created`)
  in order before the persona's utterance block.
- Graceful Stop during a persona tool loop closes the stream, keeps partial
  output and executed tool metadata, records the interruption fact, and
  leaves the transcript protocol-valid.
- Updated `PERSONA_INSTRUCTIONS` with sparse own-notes/memories guidance and
  no meta-talk, and `NARRATOR_INSTRUCTIONS` to avoid duplicating what a
  persona saved while using chat-level memories for shared world state.
  Updated README guidance.
- Tests added/updated for persona schemas, create/list/edit/delete,
  cross-persona/chat-store targeting attempts, duplicates/malformed/unknown
  calls, silence after tools, loop cap, storage/API exclusion, scene reload
  parity, live/reload UI parity, graceful Stop, and prompt guidance. Full
  suite green (178 passed).
- Plan: [meta/plans/2026-12-19_v1.5.0-persona-self-notes-memories.md](plans/2026-12-19_v1.5.0-persona-self-notes-memories.md)

## v1.4.0 — 2026-12-19

Feature release: structured, editable titled character notes and memories.

- Replaced the two append-only tools (`note_character`, `save_memory`) with
  four shared structured-entry tools selected by `kind` (`character_note` or
  `memory`) and keyed by `title`:
  - `list_entries(kind)` — discover titles/content before acting
  - `create_entry(kind, title, content)` — create a new entry; duplicate
    titles (trimmed, whitespace-collapsed, case-insensitive) are rejected with
    an error directing the model to `edit_entry`
  - `edit_entry(kind, title, content)` — update an existing entry's content
  - `delete_entry(kind, title)` — remove an existing entry
  Missing/invalid `kind`, empty titles/content, and unknown titles return
  clear tool errors. Optional `persona_id` remains available in Scene mode to
  scope entries to a persona; unknown personas error instead of silently
  falling back.
- Character notes and memories are now persisted as titled entries
  (`CharacterNote(title, content)` and `MemoryEntry(title, content,
  source_indices, created_at)`). Legacy saved chats with string
  `character_notes` and title-less memories load safely with generated
  `Note N` / `Memory N` titles preserving content; writes use the new shape.
- Auto-summarization writes memories titled `Conversation summary`
  (numbered when repeated) while keeping `source_indices` compaction intact.
- System prompts render entries as `- Title: content` grouped under character
  notes and long-term memories for both 1:1 and Scene prompts. Updated all
  bundled presets, Scene Narrator instructions, and README guidance to direct
  character-affecting facts to character notes and everything else to
  memories without duplicating facts across stores.
- Tool result messages and expandable UI entries reflect created/updated/
  deleted/listed actions (new summary titles for the four entry tools; legacy
  names still render in old chats).
- Tests cover validation and schemas, all four operations, duplicate/missing
  errors, legacy chat/persona migration, storage round-trips, title rendering,
  auto-summary titles, Scene scoping, preset guidance, and live/reload UI.
  Full suite green (165 passed).
- Plan: [meta/plans/2026-12-18_v1.4.0-structured-notes-memories.md](plans/2026-12-18_v1.4.0-structured-notes-memories.md)

## v1.3.0 — 2026-12-19

Feature release: store user data in OS per-user directories with legacy migration.

- Added `kudos/paths.py`, a stdlib-only (no `platformdirs`) dynamic resolver
  for user config/data directories. Linux uses `$XDG_CONFIG_HOME/kudos`
  (`~/.config/kudos`) and `$XDG_DATA_HOME/kudos` (`~/.local/share/kudos`);
  macOS uses `~/Library/Application Support/KUDOS`; Windows uses
  `%APPDATA%\KUDOS` / `%LOCALAPPDATA%\KUDOS`. `KUDOS_CONFIG_DIR` and
  `KUDOS_DATA_DIR` override everything (tests/portable use).
- `settings.json` moved to the config directory; saved chats moved to
  `<data>/chats/`; user prompts moved to `<data>/prompts/`. Bundled presets
  stay read-only package resources. Changed data is created on demand, works
  from any cwd and with a read-only program directory, and settings/chat JSON
  writes use atomic temp-file replacement with `0600` permissions on POSIX
  where practical.
- Startup migration copies legacy project-root `settings.json`,
  `saved chats/*.json`, and `prompts/*.md` atomically into the user
  directories only when the new locations are empty; legacy files are never
  deleted or modified, and copy failures never block startup.
- UI save notifications now display the actual tilde-shortened destination
  path instead of claiming project-root `saved chats/`.
- Updated README and `agents.md` with the user-data directory table, env
  overrides, migration behavior, and new project layout.
- Tests: new `tests/test_paths.py` covers XDG fallbacks/overrides,
  macOS/Windows defaults, settings permissions, default prompt/chat storage,
  non-destructive idempotent migration, and app startup migration; autouse
  fixture isolates tests from real user directories. Full suite green
  (154 passed).
- Plan: [meta/plans/2026-12-17_v1.3.0-user-data-directories.md](plans/2026-12-17_v1.3.0-user-data-directories.md)

## v1.2.0 — 2026-12-19

Feature release: configurable message-count context compaction.

- Replaced the token-estimate heuristics (`TOKEN_THRESHOLD`,
  `RECENT_MESSAGE_COUNT`, `SUMMARY_CHUNK_SIZE`, `_estimate_tokens`) with a
  simple active-message count rule. Defaults: **35** message threshold and
  **6**-message compaction window.
- When active (not-yet-summarized) history exceeds the threshold, the oldest
  window-sized chunk is summarized into a `MemoryEntry` with `source_indices`;
  those indices are excluded from later LLM requests while remaining in
  `session.messages`, saved chat JSON, and the UI transcript. The newest user
  message is never compacted before being answered.
- Threshold `0` disables both automatic summarization and context trimming:
  the complete history is sent to the LLM.
- `Settings` persists `message_threshold` and `compaction_window` with safe
  parsing/fallbacks for invalid, negative, or zero-window values; Settings
  exposes both fields and saves sanitized values. Engines created from Setup
  and Continue receive the persisted settings.
- Tests: engine coverage for count-based summarization/oldest window, threshold
  zero full-history request, custom threshold/window, summarization failure;
  config validation and Settings UI save/preset/validation; engine settings
  propagation. Full suite green (146 passed).
- Plan: [meta/plans/2026-12-17_v1.2.0-message-count-compaction.md](plans/2026-12-17_v1.2.0-message-count-compaction.md)

## v1.1.2 — 2026-12-19

Patch release: remember the selected color theme across restarts.

- `Settings` gains a persisted `theme` field (default `"kudos"`), loaded
  backward-compatibly from older `settings.json` files.
- `KudosApp.on_mount()` restores known saved themes; unknown/blank names fall
  back to `"kudos"` and persist the sanitized choice without crashing. Changes
  during a session (command palette / `app.theme`) are saved atomically while
  preserving all unrelated settings.
- Tests: settings round-trip/defaults, startup restore, invalid-name fallback,
  and runtime theme-change persistence. Full suite green (142 passed).
- Plan: [meta/plans/2026-12-17_v1.1.2-persist-color-theme.md](plans/2026-12-17_v1.1.2-persist-color-theme.md)

## v1.1.1 — 2026-12-19

Patch release: Settings model picker populated from the endpoint.

- Settings now shows a **Model** dropdown fed asynchronously by
  `OpenAICompatibleClient.list_models()` using the current endpoint and API-key
  fields, with a **Refresh models** button and automatic refresh when those
  fields change. Inline status reports loading, count, empty, and error states
  (plus a warning notification on failures); UI remains responsive.
- The saved model is preserved even when the server does not list it, and
  `Custom…` reveals an editable model field for manual ids (also used when
  `/models` fails or returns nothing). Selecting a listed model fills the
  editable field; saving still validates endpoint/model and persists via
  `settings.json`.
- Tests: mocked `/models` coverage for populated list/save, unlisted saved model
  and custom entry, failure/empty fallbacks, and refresh with updated endpoint
  and key. Full suite green (138 passed).
- Plan: [meta/plans/2026-12-17_v1.1.1-settings-model-dropdown.md](plans/2026-12-17_v1.1.1-settings-model-dropdown.md)

## v1.1.0 — 2026-12-19

Feature release: per-speaker titled chat boxes in the transcript.

- Scene-mode Narrator narration and every persona utterance now render in
  their own bordered chat box with a visible title (`Narrator` or the
  persona's name), live while streaming and on reload from stable persona
  ids. Persona speech no longer repeats its name in the Markdown body.
- 1:1 chats use the same clean titled box (`Assistant`) and keep their
  existing transcript behavior. Thinking blocks and expandable tool-call
  entries remain collapsed by default.
- Plan: [meta/plans/2026-12-17_v1.1.0-per-speaker-chat-ui.md](plans/2026-12-17_v1.1.0-per-speaker-chat-ui.md)

## v1.0.3 — 2026-12-19

Patch release: the scene editor is now a page under Settings and persists.

- The v1.0.0 scene editor lived in the New Chat setup flow as a modal dialog
  gated by selecting Scene mode, and its draft was discarded when leaving
  setup. Per the clarified design it is now its own **SceneEditorScreen**
  reachable from Settings via a "Scene editor…" button.
- The page edits one **system prompt**, a **Conversation mode** toggle (1:1
  chat / Scene), and a **Personas** section visible only in Scene mode (cast
  list + add name/description). **Save works in both modes**; hidden personas
  are preserved when saving in 1:1 mode. Back/Escape returns to Settings.
- Scene configuration is persisted in `settings.json` (`mode`, `scene_prompt`,
  `scene_personas` as name/description entries). Loading is defensive: older
  files get defaults, invalid modes fall back to 1:1, malformed persona entries
  are skipped.
- Settings saves use `dataclasses.replace` so saving endpoint/model/prompt does
  not wipe the saved scene configuration.
- SetupScreen no longer has the mode dropdown, scene settings button, or
  in-memory draft. New chats follow the saved configuration: Scene mode hides
  the 1:1 prompt widgets, shows a scene summary, and starts a `SceneEngine`
  chat with the saved scene prompt and a fresh copy of the saved personas;
  1:1 mode keeps the preset/prompt flow seeded from the saved system prompt
  when set.
- Saving chats is unchanged and works for both 1:1 and Scene chats.
- Tests: config defaults/round-trip/defensive loading, Settings scene editor
  flow (saves in Scene and 1:1 modes, persona visibility, settings
  preservation), Setup following saved config in both modes, and scene chat
  manual save. Full suite green (133 passed).
- Plan: [meta/plans/2026-12-19_v1.0.3-scene-editor-under-settings.md](plans/2026-12-19_v1.0.3-scene-editor-under-settings.md)

## v1.0.2 — 2026-12-19

Patch release: scene prompt formatting and structural prompt tests.

- Fixed `PERSONA_INSTRUCTIONS` injecting accidental line breaks and
  eight-space indentation into every persona system prompt (it was an indented
  multiline f-string). Rebuilt with clean implicit string concatenation;
  wording unchanged.
- Replaced exact-prose prompt assertions in `tests/test_scene.py` with
  structural composition checks: default/custom prompt fallback, shared
  Narrator instructions always appended (custom scene prompt and empty cast
  included), roster/status/deactivation reason/description injection,
  interruption facts, and persona identity/notes/memories/instructions plus
  the existing persona-context checks. Prompt prose is no longer pinned
  phrase-by-phrase.
- Added a regression guard that composed narrator and persona prompts contain
  no injected indentation.
- Includes the scene prompt wording refresh already present in the working
  tree; no engine, storage, or UI behaviour changed.
- Tests: full suite green (126 passed).
- Plan: [meta/plans/2026-12-19_v1.0.2-scene-prompt-test-cleanup.md](plans/2026-12-19_v1.0.2-scene-prompt-test-cleanup.md)

## v1.0.1 — 2026-12-19

Bug fix release: scene voice discipline.

- The Narrator no longer gets licence to speak for the personas. The default
  direction ("decide who speaks") and the instructions now state the
  division of labour explicitly: the Narrator describes the setting, events,
  and consequences; every persona word, thought, and action exists only as
  that persona's own `trigger_persona` reply. The rule lives in the shared
  instructions, so it holds even with a custom scene prompt.
- The role discipline now protects the **user** too: the ambiguous
  "plus the user" wording is gone, and the Narrator never decides the
  user's words, thoughts, feelings, choices, or actions — the user acts
  only through their own messages.
- The narrator instructions were tightened: give one persona the floor at a
  time (`trigger_persona` once per reply, wait for the result before
  continuing), treat a direction as intent rather than a script of exact
  words, never fill in a `[silent]` reply, handle an empty cast
  (`create_persona` / `list_personas`), distinguish persona memories from
  world memories, treat mid-scene user messages as in-world acts, stay
  in-world (no tool/prompt/interface/meta talk), and end the turn explicitly
  by writing narration and stopping tool calls.
- The `trigger_persona` tool description repeats the rule ("Every word a
  persona speaks must go through this tool - never write their lines
  yourself").
- Persona turns must stay brief: "one to three short sentences of dialogue
  or action, in character"; personas no longer describe the surroundings
  (that is the Narrator's job).
- Tests: prompt-content tests for the narrator rules (default + custom scene
  prompt + empty cast + tool schema) and the persona brevity wording. Full
  suite: 125 passed.
- Plan: [meta/plans/2026-12-19_v1.0.1-scene-voice-discipline.md](plans/2026-12-19_v1.0.1-scene-voice-discipline.md)

## v1.0.0 — 2026-12-19

Feature release: scene mode — a Narrator directing multiple personas.

- New **Scene** conversation mode alongside 1:1 chat. The setup screen gains
  a mode selector and a **Scene settings…** editor (on the always-visible
  mode row) for the scene system prompt and upfront persona creation.
- **Narrator orchestration** (`kudos/core/scene.py`): the Narrator streams
  narration and calls on personas via the `trigger_persona` tool (optional
  in-scene direction); the engine waits for each persona's output, feeds it
  back, and lets the Narrator continue from it. The same persona can be
  triggered repeatedly; generation ends when the user gets the floor.
- **Personas may stay silent**: refusing to comment is intended behaviour —
  the engine records it as a silence marker and the UI shows
  "{name} stays silent".
- **Cast management tools**: the Narrator can `create_persona` on the fly,
  `list_personas` (all personas, including deactivated, with one-sentence
  descriptions), `deactivate_persona` (with an in-story reason), and
  `reactivate_persona`. Personas are never deleted; deactivated personas
  keep their memories and character notes, and the Narrator's context always
  exposes the currently active cast.
- **Butt-ins**: typing while generation runs queues the message (shown
  immediately, marked *queued*); it is guaranteed to become the Narrator's
  next input when the current round finishes — even mid wrap-up, which earns
  one extra Narrator round instead of ending the turn.
- **Graceful Stop in scenes**: Stop interrupts between streamed events,
  keeps the partial output, records an in-world interruption fact that
  persists across reload and is shown to the Narrator (and personas) on the
  next turn, and fills any remaining tool results so the history stays
  protocol-valid. The 1:1 cancel-and-rollback path is unchanged.
- **Storage**: per-chat JSON keeps personas (with their own memories/notes)
  separate from the transcript; utterances are attributed by stable persona
  id on the trigger's tool-result message. Old 1:1 saves load unchanged
  (missing keys default to chat mode).
- **Transcript UI**: speaker-attributed streaming blocks — Narrator text in
  assistant blocks, persona speech in its own labelled block; scene tool
  calls render as collapsed entries with scene-aware titles, identical live
  and on reload.
- Bug fix: `ChatScreen._generating` was never set to `True` (the
  re-send guard was dead code); `_set_generating` is now the single source
  of truth, which the butt-in guard relies on.
- Tests: 20 engine tests (orchestration, refusal, re-trigger, cast tools,
  activation states, butt-in queueing, stop semantics, stop-fact
  persistence, reload attribution, legacy compatibility, round cap) and
  7 UI tests (scene editor, streaming blocks, butt-in, graceful Stop,
  reload rendering). Full suite: 124 passed.
- Plan: [meta/plans/2026-12-17_v1.0.0-scene-multi-persona.md](plans/2026-12-17_v1.0.0-scene-multi-persona.md)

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