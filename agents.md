# Working in KUDOS

Guidance for AI agents (and humans) contributing to this project.

## Project identity

KUDOS is a local AI companion chat TUI built on **OpenAI-compatible endpoints**
(Ollama, LM Studio, vLLM, remote APIs). It is a recode of the older `KUNO`
project which lives in `../KUNO`. **Never modify `../KUNO`** — it is a reference.

## Stack rules

- Python 3.13, Textual >= 8, httpx. Dev: pytest.
- No `ollama`, no `openai` SDK. All LLM traffic goes through `kudos/llm/client.py`
  using raw Chat Completions + SSE.
- Only use CSS variables and widget APIs verified against the installed Textual
  version. KUNO broke because it used removed variables (`$panel-darken-1`,
  `$panel-lighten-3`). Before using a `$variable` in TCS/Python CSS, confirm it
  exists (e.g. inspect `textual.design`).
- Keep the TUI free of terminal bleed: no `print()`, no ANSI writes outside the
  app. Diagnostics go to a log or the UI status bar.

## Versioning workflow (required)

Versions follow the `vMAJOR.MINOR.PATCH` scheme:

- **MAJOR** — major release / milestone
- **MINOR** — feature or breaking change
- **PATCH** — non-breaking change or bug fix

Stored in `kudos/__init__.py` (`__version__`) and as a git tag on release.

For every meaningful change:

1. Create a plan file: `meta/plans/YYYY-MM-DD_vX.Y.Z-slug.md` (date = day of the
   change). Content: why, decisions, scope, acceptance criteria.
2. Update `meta/CHANGELOG.md` with an entry for the version, linking the plan.
3. Bump `__version__` in `kudos/__init__.py` per the scheme above (feature or
   breaking change → MINOR, non-breaking change/bug fix → PATCH, major release →
   MAJOR).
4. Commit with a message referencing the version, e.g. `v0.1.1: fix SSE keep-alive handling`.
5. Tag the release commit: `git tag v0.1.1`.

Trivial changes (typos, comment fixes) do not need a plan file, but still get a
PATCH bump if they ship.

## Code conventions

- Dataclasses for domain objects (`kudos/core/session.py`), plain dicts only at
  the API boundary.
- Chats and settings are JSON on disk; writes must be atomic (temp file +
  `os.replace`). User data lives in per-user OS directories resolved by
  `kudos/paths.py` (stdlib only — never add `platformdirs` as a dependency);
  never write settings/chats/templates/prompts next to the program source. Never store
  secrets except the optional API key in `settings.json`, saved with `0600`
  permissions on POSIX.
- The engine (`kudos/core/engine.py`) must stay UI-free: it communicates only
  through the event callback. UI code lives under `kudos/ui/`.
- Reasoning/tool-call field extraction must stay defensive (several servers name
  fields differently); never assume a single schema.
- No debug prints, no mock/fake clients left in production paths (tests may use them).

## Testing

- `python3 -m pytest` from the project root must pass before committing.
- On this machine a stale user-site `platformdirs` (4.11.5) shadows the system
  copy and crashes pytest at startup; run tests as
  `python3 -m pytest -p no:platformdirs` until the user-site package is fixed.
- LLM behavior is tested with fake clients and recorded-style SSE fixtures in
  `tests/` — never hit the network in unit tests.
- New engine/client features need a unit test in the same change.
- Smoke test against a real server: point `OpenAICompatibleClient` at
  `http://localhost:11434/v1` and run one `ChatEngine.send()` turn; verify
  content deltas arrive (and reasoning deltas for thinking models like qwen3).

## Files that matter

| Path | Purpose |
| --- | --- |
| `kudos/config.py` | settings.json (endpoint, key, model, default template) |
| `kudos/paths.py` | per-user config/data directories, overrides, legacy migration |
| `kudos/core/templates.py` | named chat templates (bundled + user JSON library) |
| `kudos/core/engine.py` | turn loop, tool dispatch, auto-summarization |
| `kudos/llm/client.py` | OpenAI-compatible SSE client |
| `kudos/llm/tools.py` | tool schemas + dispatch |
| `kudos/ui/app.py` | app shell, theme, global CSS |
| `kudos/presets/` | bundled system-prompt presets |
| `meta/plans/` | dated version plans (see workflow above) |