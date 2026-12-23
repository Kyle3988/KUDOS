# KUDOS

## Who or what is "KUDOS"?

*KUDOS is a local AI companion chat app for your terminal.*
*It talks to any OpenAI-compatible endpoint — Ollama, LM Studio, vLLM, or a remote API — with streamed replies, native thinking blocks, tool calls, and multi-character roleplay.*
*It's a ground-up recode of the older KUNO project, rebuilt on modern Textual with a screen-based UI and a UI-free chat engine.*

> **AI disclosure:** KUDOS was written primarily by AI coding agents, with human direction and review. That includes the tests and bundled presets. Treat it as experimental software — read the code before trusting it with anything sensitive.

[![Build](https://github.com/Kyle3988/KUDOS/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/Kyle3988/KUDOS/actions/workflows/build.yml?query=branch%3Amain)
[![Latest release](https://img.shields.io/github/v/release/Kyle3988/KUDOS?include_prereleases&label=release)](https://github.com/Kyle3988/KUDOS/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

## What can it do?

![KUDOS in Scene mode: the Narrator sets the scene, then June Calloway answers as a persona](screenshots/KudosPreview.png)

### How KUDOS responds: Narrator, Assistant, and personas

To the model behind the screen, KUDOS is a conversation with a role prompt. To
you, the transcript shows *who* is speaking:

- **You** — your messages, shown as `You:`.
- **Assistant** — in a 1:1 chat, a single companion replies in one box,
  following the template's system prompt.
- **Narrator** — in a Scene chat, the voice of the world: describes what
  happens, plays background characters, and decides when to give someone the
  floor.
- **Personas** — named characters in a Scene, each with a description, their
  own character notes, and their own memories. When the Narrator gives a
  persona the floor, that persona writes a reply in its own colored box.

A persona isn't a separate model. It's the same model you configured, but
prompted as that character using only what it knows: its description, its
character notes, its memories, and the recent scene. The Narrator is the same
model too, with the scene prompt plus the shared chat-level notes and memories.
That separation is what makes a room full of characters feel like separate
people instead of one assistant wearing hats.

### Scene mode vs 1:1 mode

- **1:1 chat** is a normal conversation with one Assistant — use **Kudos
  default**, or make your own template in **Settings > Scene editor**.
- **Scene mode** adds a Narrator and a cast — try **Midnight Diner** or
  **Dungeon Master** (which starts with an empty cast and builds it as
  characters appear). While a Scene is generating, you can still butt in:
  **Send** becomes **Queue** (or press `Ctrl+Enter`) and your message is shown
  immediately, then delivered to the Narrator on the next round. The Narrator
  can also invent new personas mid-scene and bring them in:

![The Narrator creating a new persona mid-scene](screenshots/DynamicCharacterCreationExample.png)

![The Narrator giving the new persona the floor; Rone Meetseek replies in his own box](screenshots/GivingPersonasTheFloorExample.png)

### Notes, memories, and tool calls

The model can call tools to keep track of things: `create_entry`, `edit_entry`,
`delete_entry`, and `list_entries` store character notes and long-term memories
(Scene personas keep their own too). It can also create/trigger personas in
Scene mode. The model decides when to call them; the transcript shows a
collapsed, expandable block with the exact tool name, arguments, and result.

Thinking blocks and tool-call entries are **hidden by default** so the
transcript stays a clean conversation. Hit **Show extra** in the chat header to
reveal them, then click a block to expand it:

![An expanded create_entry call showing the recorded character note and result](screenshots/CharacterEntriesExample.png)

### The rest

- **Any OpenAI-compatible endpoint** — Ollama, LM Studio, vLLM, or a hosted
  API. No vendor SDKs; streaming is raw SSE over `httpx`.
- **Thinking blocks** — reasoning models (qwen3, deepseek-r1, etc.) show a
  collapsible **Thinking** block per turn (under **Show extra**).
- **Live activity line** — while generating, a line at the bottom says what the
  Narrator, Assistant, or a persona is doing (thinking, responding, noting
  down).
- **Automatic memory** — when a chat grows past its message threshold, a
  background turn summarizes older messages into a titled memory so context
  stays small.
- **Named templates** — one library for New Chat. Each template stores a name,
  mode, prompt, (for Scene) a starting cast, and the optional AI-speaks-first
  opening. Manage them in **Settings >
  Scene editor**; bundled presets (Kudos default, Dungeon Master, Midnight
  Diner, Spaceship AI, Potato Consultant) are read-only and can be duplicated.
- **Saved chats** — every conversation is JSON on disk, with atomic writes, an
  explicit Save button, and auto-save after each turn.
- **Rewind or fork** — the chat header's **Rewind** button lists the visible
  transcript. **Rewind** truncates the chat in place; **Fork here** branches a
  new saved chat from that point. Selecting a user message puts its text back
  in the input for editing.
- **Interruptible generation** — stop mid-stream; the session rolls back
  cleanly and your typed text is restored.
- **Optional auto-continue** — off by default. When enabled in **Settings**,
  KUDOS takes another turn on its own (Assistant in 1:1 chats, Narrator in
  Scene chats) after a configurable number of idle seconds. Typing or sending
  a message, pressing Stop, or leaving the chat cancels the pending timer, and
  the continuation adds no fake user message to the transcript.
- **AI speaks first** — off by default per template. Enable **AI speaks first**
  in **Settings > Scene editor**: leave the opening field empty and the AI
  writes its own greeting (Assistant in 1:1 chats, Narrator setting the stage in
  Scene chats), or type text and it becomes the first AI message verbatim, with
  no generation. The opening is a normal transcript message — it persists and is
  rewindable. Stopping a generated opening mid-stream rolls the chat back to
  empty, so you always take the floor.

## Run it (no Python required)

Prebuilt binaries are built by CI on every push to `main` and for every tagged release.

**[Download the latest build](https://github.com/Kyle3988/KUDOS/releases/tag/dev-latest)** — `dev-latest` is rebuilt from the current `main` commit (a rolling prerelease). For stable binaries, pick a version from [all releases](https://github.com/Kyle3988/KUDOS/releases). Build status and logs are on the [Build workflow page](https://github.com/Kyle3988/KUDOS/actions/workflows/build.yml?query=branch%3Amain).

| Platform | Archive | Requirements |
| --- | --- | --- |
| Linux x86_64 | `kudos-<version>-linux-x86_64.tar.gz` | glibc 2.35+ (Ubuntu 22.04+, Debian 12+, current Arch) |
| Windows x86_64 | `kudos-<version>-windows-x86_64.zip` | Windows 10/11, [Windows Terminal](https://aka.ms/terminal) recommended |

On Linux:

```bash
tar -xzf kudos-<version>-linux-x86_64.tar.gz
./kudos
```

On Windows, unzip the archive and run `kudos.exe` from Windows Terminal.

Each archive has a `SHA256SUMS-<platform>` file next to it. The binaries are **unsigned**, so Windows SmartScreen will warn you ("More info → Run anyway"). Prebuilt binaries are not available for macOS — see **Build locally** below.

## First time setup with Ollama

1. **Install Ollama** from https://ollama.com/download (the Linux install script on that page is the quickest route).

2. **Pull the model:**
```bash
ollama pull gemma4:12b
```

3. **Make a 64k-context copy with a Modelfile.** Ollama defaults to a 4k context on machines with less than 24 GiB VRAM, and KUDOS uses Ollama's OpenAI-compatible `/v1` endpoint, which ignores per-request context options — so the context gets baked into a derived model. Save this as `Modelfile` (no extension):
```dockerfile
FROM gemma4:12b
PARAMETER num_ctx 65536
```
Then create it:
```bash
ollama create gemma4-64k -f Modelfile
ollama show gemma4-64k --modelfile   # confirm num_ctx 65536
```

`ollama create` reuses the already-pulled `gemma4:12b` blobs, so this does not download or duplicate the ~8 GB of weights. Use `gemma4-64k` in KUDOS, not `gemma4:12b`.

4. **Check it loaded at 64k:** `ollama ps` should show the context as `65536`. If it still says `4096`, the request isn't hitting the derived model.

KUDOS's defaults are already set for this setup: endpoint `http://localhost:11434/v1`, model `gemma4-64k`, empty API key.

**Hardware note:** `gemma4:12b` is ~8 GB of weights. At 64k context a 16 GB GPU (or Apple unified memory) keeps it fully on GPU; on smaller GPUs Ollama spills to system RAM and gets slow. Lower `num_ctx` in the Modelfile if needed.

<details>
<summary>Server-wide alternative</summary>

`OLLAMA_CONTEXT_LENGTH=65536` in the Ollama server's environment raises the default for every model. The Modelfile is recommended because it's per-model and survives restarts and upgrades.

</details>

`gemma4:12b` is Apache-2.0 and supports up to 256k context, so 64k is a sensible default rather than the model limit. KUDOS is not affiliated with Ollama, Google, or the Gemma team.

## Start KUDOS

Run the downloaded binary (`./kudos` on Linux, `kudos.exe` on Windows), or from source:

```bash
python3 -m pip install -r requirements.txt
python3 main.py
```

Or run it as a module:

```bash
python3 -m kudos
```

`kudos --version` and `kudos --help` work without opening the UI. Requires **Python 3.13+** with `textual >= 8` and `httpx`.

When KUDOS opens, you get a start menu. Pick **New chat**, confirm the pre-filled endpoint (`http://localhost:11434/v1`), model (`gemma4-64k`), and an empty API key, choose a template, and press **Test connection** → **Start chat**. The endpoint/model/key on this screen apply to that chat; global defaults live in **Settings**.

## Close KUDOS

Press `Ctrl+Q` to quit. Closing KUDOS does not stop Ollama. To unload the model, run:

```bash
ollama stop gemma4-64k
```

## Chats, templates, and where your data lives

KUDOS never writes user data next to the program, so it can run from a read-only folder or from any working directory. Paths are resolved with the standard library only (`kudos/paths.py`):

| Platform | Config (`settings.json`) | Data (`chats/`, `templates.json`, `prompts/`) |
| --- | --- | --- |
| Linux | `$XDG_CONFIG_HOME/kudos` or `~/.config/kudos` | `$XDG_DATA_HOME/kudos` or `~/.local/share/kudos` |
| macOS | `~/Library/Application Support/KUDOS` | `~/Library/Application Support/KUDOS` |
| Windows | `%APPDATA%\KUDOS` | `%LOCALAPPDATA%\KUDOS` (falls back to `%APPDATA%`) |

Set `KUDOS_CONFIG_DIR` and/or `KUDOS_DATA_DIR` to override these locations. On startup, legacy project-root data (`settings.json`, `saved chats/*.json`, `prompts/*.md`) is copied atomically into the new locations when the new locations are empty; legacy files are never deleted or modified.

Chats are saved both explicitly with the **Save** button and automatically after each turn. Their transcripts, notes, memories, and cast state live in the per-user data directory.

Named templates live in `<data>/templates.json` (atomic writes). Bundled presets stay read-only resources in `kudos/presets/` and appear as bundled templates. By default a preset is a 1:1 chat prompt; it can opt into Scene mode and declare a starting cast with front matter:

```markdown
---
mode: scene
persona: June Calloway | The diner's warm, unflappable owner.
---
You are the Narrator of Midnight Diner...
```

On first startup after upgrading, legacy prompts in `<data>/prompts/` and legacy custom/scene settings are imported into templates without deleting the old prompt files.

## Settings: what influences what

Open **Settings** from the main menu. Values are saved to `settings.json` and
are read when a chat is opened, so save before starting or resuming a chat.
Per-chat state (a chat's template prompt, cast, notes, and memories) lives in
that chat's JSON file and is **not** rewritten when you change settings or
edit a template later.

| Setting | What it influences |
| --- | --- |
| **Endpoint** + **API key** | Which OpenAI-compatible server receives every request for chats opened after saving: replies, tool-loop follow-ups, persona turns, and background memory summaries. |
| **Model** | The model id requested for all of the above. KUDOS uses one model for Assistant/Narrator, personas, and memory summarization. **Refresh models** queries the endpoint; pick **Custom…** to type an id the server doesn't list. |
| **Default template for new chats** | Preselects the template in **New chat**, which decides 1:1 vs Scene, the starting prompt, and (for Scene) the starting cast. It doesn't affect existing chats, and you can still pick a different template per chat. |
| **Scene editor…** | Edits the template library: name, 1:1/Scene mode, system/scene prompt, starting cast, and the optional **AI speaks first** opening (empty field = AI-generated opening; text = that exact first AI message). Bundled presets are read-only; duplicate one to edit it. Changes apply to chats started afterwards. |
| **Message threshold for context compaction** | Active-message count above which KUDOS summarizes older messages into a memory in the background (default `35`). `0` disables automatic compaction. |
| **Compaction window** | How many of the oldest messages are folded into one summary per pass (default `6`). |
| **Auto-continue chat after inactivity** | Off by default. When switched on, starts a new Assistant/Narrator turn after the configured number of idle seconds without user input (default `30`). Useful for letting a Scene or roleplay keep moving; any typed input, Send, Stop, or leaving the chat cancels the pending timer. |
| **Theme** | Color scheme. Pick one from the Textual command palette; the choice is remembered in `settings.json`. |

If a model acts strangely after you change the endpoint or model, check this
screen first: everything, including which tools a persona chooses to use, is
driven by the selected model.

## Key bindings

| Key | Action |
| --- | --- |
| `Ctrl+Enter` | Send message (queues a butt-in while a Scene is generating) |
| `Ctrl+S` | Stop generation |
| `Ctrl+Q` | Quit |
| `Tab` | Move focus |

## Build locally

Requires **Python 3.13+**:

```bash
python3 -m pip install -r requirements.txt
python3 main.py
```

To build a standalone binary yourself, see [`packaging/README.md`](packaging/README.md).

## Project layout

```
main.py               entry point
kudos/
  __main__.py         CLI entry (`python -m kudos`, `--version`, `--help`)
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
packaging/            PyInstaller spec, build pins, local build notes
.github/              CI build workflow, Dependabot, issue/PR templates
meta/                 plans + changelog (versioning workflow)
LICENSE               MIT
```

## Development

```bash
python3 -m pytest            # full suite (unit + headless UI)
```

CI runs the suite on every PR and builds Linux/Windows binaries on pushes to `main` and version tags (`.github/workflows/build.yml`). Versioning follows SemVer with a dated plan per change — see [`agents.md`](agents.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), and [`meta/CHANGELOG.md`](meta/CHANGELOG.md).

## Known limitations

- Prebuilt binaries are unsigned; Windows SmartScreen will warn.
- Linux binaries need glibc 2.35+; there is no macOS prebuilt binary yet.
- Plain Windows `conhost` works but is limited — use Windows Terminal.
- KUDOS stores chats, settings, and the optional API key as plain files on disk (see [`SECURITY.md`](SECURITY.md)).
- The codebase is largely AI-written; review before relying on it.

## License

[MIT](LICENSE)
