# KUDOS

A local AI companion chat TUI for the terminal, built on modern
[Textual](https://textual.textualize.io/) (>= 8). KUDOS talks to any
**OpenAI-compatible** endpoint — Ollama, LM Studio, vLLM, or a remote API —
with streamed replies, native model reasoning, and tool calls.

KUDOS is a ground-up recode of the older `KUNO` project, rebuilt on current
Textual APIs with a clean screen-based UI and a UI-free chat engine.

## Features

- **OpenAI-compatible endpoints** — point KUDOS at `http://localhost:11434/v1`
  (Ollama), LM Studio, vLLM, or any hosted Chat Completions API. No vendor SDKs;
  streaming is raw SSE over `httpx`.
- **Native reasoning** — when your model thinks (qwen3, deepseek-r1, etc.), its
  reasoning stream appears in a collapsible **Thinking** block per turn. Field
  extraction is defensive across server naming differences
  (`reasoning` / `reasoning_content` / `thinking`).
- **Clean transcript toggle** — the chat header's **Hide extra / Show extra**
  button hides Thinking blocks and tool-call entries so only the main
  conversation/scene is visible.
- **Live activity indicator** — while generating, a line at the bottom of the
  chat shows what the Narrator, Assistant, or a specific persona is doing
  (thinking, responding, or noting down).
- **Structured notes & memories** — the assistant can call four shared tools
  selected by `kind` (`character_note` vs `memory`) and `title`:
  - `list_entries` — discover existing titled entries before acting
  - `create_entry` — record durable character notes or long-term memories
  - `edit_entry` / `delete_entry` — correct or remove entries by title
  In Scene mode, each triggered persona can use these same four tools on its
  own notes and memories during its turn; the Narrator keeps the shared
  chat-level stores.
- **Automatic memory** — when the conversation grows long, a background turn
  summarizes older messages into titled durable memory so context stays small.
- **Named chat templates** — one template library for New Chat. Each template
  stores a name, mode (1:1 chat or Scene), system/scene prompt, and (for Scene)
  the starting persona cast. Manage templates in **Settings > Scene editor**:
  create, edit, rename, duplicate, or delete user templates. Bundled presets
  (Kudos default, Dungeon Master, Midnight Diner, Spaceship AI, Potato
  Consultant) are read-only and can be duplicated into editable templates.
  A bundled preset may be 1:1 or Scene, with its mode and starting cast
  declared in optional Markdown front matter. New Chat only picks a template
  and shows a read-only preview.
- **Scene mode** — multi-persona roleplay with a Narrator and a cast of
  characters; each persona records notes and memories in its own stores.
- **Saved chats** — every conversation is JSON on disk in the per-user data
  directory (`~/.local/share/kudos/chats` by default on Linux), with atomic
  writes, an explicit Save button, and auto-save after each turn.
- **Rewind or fork a chat** — the chat header's **Rewind** button lists the
  visible transcript messages. **Rewind** truncates the current chat in place
  (with confirmation, auto-saved); **Fork here** branches a new saved chat
  from that point and leaves the original untouched. Selecting a user message
  restores its text into the input for editing/resending; auto-summary
  memories covering removed messages are pruned while durable notes and cast
  state are kept.
- **Interruptible generation** — stop mid-stream; the session rolls back cleanly
  to its pre-turn state and your typed text is restored.

## Requirements

- Python 3.13+
- `textual >= 8`, `httpx` (see `requirements.txt`)

## Install & run

```bash
cd KUDOS
python3 -m pip install -r requirements.txt
python3 main.py
```

## First chat

1. From the menu press **New chat**.
2. Enter an endpoint, for example:
   - Ollama: `http://localhost:11434/v1` (API key can stay empty)
   - Any OpenAI-compatible server with its own base URL and key
3. Enter a model name (e.g. `qwen3:8b`, `llama3.1:8b`).
4. Pick a template (the system prompt, mode, and any Scene cast are shown in a
   read-only preview). Templates are created and edited in **Settings > Scene
   editor**; bundled presets are read-only and can be duplicated.
5. **Test connection** verifies the endpoint, then **Start chat**.

Settings (endpoint / key / model / default template / theme / compaction)
persist in the per-user config directory's `settings.json`
(`~/.config/kudos/settings.json` on Linux; `0600` file permissions when saved
on POSIX) and can be changed anytime from the menu's **Settings** screen.

## User data directories

KUDOS never writes user data next to the program, so the installation
directory can be read-only and KUDOS can be started from any working directory.
Paths are resolved with the standard library only (`kudos/paths.py`):

| Platform | Config (`settings.json`) | Data (`chats/`, `templates.json`, `prompts/`) |
| --- | --- | --- |
| Linux | `$XDG_CONFIG_HOME/kudos` or `~/.config/kudos` | `$XDG_DATA_HOME/kudos` or `~/.local/share/kudos` |
| macOS | `~/Library/Application Support/KUDOS` | `~/Library/Application Support/KUDOS` |
| Windows | `%APPDATA%\KUDOS` | `%LOCALAPPDATA%\KUDOS` (falls back to `%APPDATA%`) |

Set `KUDOS_CONFIG_DIR` and/or `KUDOS_DATA_DIR` to override these locations
(useful for portable use and tests). On startup, legacy project-root data
(`settings.json`, `saved chats/*.json`, `prompts/*.md`) is copied atomically
into the new locations when the new locations are empty. Legacy files are
never deleted or modified, so nothing is lost if you downgrade.

Named templates live in `<data>/templates.json` (atomic writes).
Out-of-the-box bundled presets remain read-only package resources in
`kudos/presets/` and appear as bundled templates. By default a preset is a
1:1 chat prompt; a preset can opt into Scene mode and declare its starting
cast with a small front-matter block:

```markdown
---
mode: scene
persona: June Calloway | The diner's warm, unflappable owner.
---
You are the Narrator of Midnight Diner...
```

On first startup after
upgrading, saved legacy prompts in `<data>/prompts/` and legacy custom/scene
settings are imported into templates without deleting the old prompt files.
Legacy prompt files are no longer used by New Chat.

## Key bindings

| Key | Action |
| --- | --- |
| `Ctrl+Enter` | Send message |
| `Ctrl+S` | Stop generation |
| `Ctrl+Q` | Quit |
| `Tab` | Move focus |

## Project layout

```
main.py               entry point
kudos/
  config.py           settings.json load/save (user config dir)
  paths.py            stdlib per-user directory resolver + legacy migration
  core/
    session.py        chat session + message model
    storage.py        JSON chat storage (atomic writes, user data dir)
    templates.py      named chat templates (bundled + user JSON library)
    presets.py        bundled prompt presets
    prompts.py        legacy user-saved prompt library (migration only)
    engine.py         turn loop, tool dispatch, auto-summarization
  llm/
    client.py         OpenAI-compatible SSE client
    events.py         streaming/turn events
    tools.py          tool schemas + execution
  presets/            bundled system-prompt presets (read-only)
  ui/
    app.py            app shell, theme
    theme.py          KUDOS color theme
    screens/          menu, setup, chat, settings, scene editor
tests/                unit + headless UI tests (Pilot)
meta/                 plans + changelog (versioning workflow)
```

## Development

```bash
python3 -m pytest            # full suite (unit + headless UI)
```

Versioning follows SemVer with a dated plan per change — see
[`agents.md`](agents.md) and [`meta/CHANGELOG.md`](meta/CHANGELOG.md).