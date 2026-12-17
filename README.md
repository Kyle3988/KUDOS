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
- **Tool calls with side effects** — the assistant can call:
  - `note_character` — record durable character notes (personality, relationships)
  - `save_memory` — store long-term memory the model can rely on later
- **Automatic memory** — when the conversation grows long, a background turn
  summarizes older messages into durable memory so context stays small.
- **Presets** — bundled system-prompt templates (Kudos default, Dungeon Master,
  Spaceship AI, Potato Consultant). Editable per chat; edits never overwrite the
  bundled files.
- **Saved chats** — every conversation is JSON on disk in `saved chats/`, with
  atomic writes, an explicit Save button, and auto-save after each turn.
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
4. Pick a preset or write your own system prompt.
5. **Test connection** verifies the endpoint, then **Start chat**.

Settings (endpoint / key / model / default prompt) persist in `settings.json`
(gitignored — it may contain an API key) and can be changed anytime from the
menu's **Settings** screen.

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
  config.py           settings.json load/save
  core/
    session.py        chat session + message model
    storage.py        JSON chat storage (atomic writes)
    presets.py        bundled prompt presets
    engine.py         turn loop, tool dispatch, auto-summarization
  llm/
    client.py         OpenAI-compatible SSE client
    events.py         streaming/turn events
    tools.py          tool schemas + execution
  presets/            bundled system-prompt presets
  ui/
    app.py            app shell, theme
    theme.py          KUDOS color theme
    screens/          menu, setup, chat, settings
tests/                unit + headless UI tests (Pilot)
meta/                 plans + changelog (versioning workflow)
saved chats/          your conversations (gitignored)
```

## Development

```bash
python3 -m pytest            # full suite (unit + headless UI)
```

Versioning follows SemVer with a dated plan per change — see
[`agents.md`](agents.md) and [`meta/CHANGELOG.md`](meta/CHANGELOG.md).