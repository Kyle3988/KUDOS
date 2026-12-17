# Changelog

All notable changes to KUDOS are documented here. Versions follow SemVer;
each entry links to its dated plan file in `meta/plans/`.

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