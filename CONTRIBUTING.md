# Contributing to KUDOS

Thanks for considering a contribution! Start with [`agents.md`](agents.md) —
it holds the project conventions, stack rules, testing notes, and the required
versioning workflow.

## Quick setup

```bash
python3 -m pip install -r requirements.txt
python3 main.py
```

Run the test suite before opening a PR:

```bash
python3 -m pytest
```

If `platformdirs` from your user site shadows the system copy and crashes
pytest on startup (a known machine-specific issue), run
`python3 -m pytest -p no:platformdirs`.

## Pull requests

- Keep the engine (`kudos/core/engine.py`) UI-free and add tests for new
  engine/client behavior.
- Follow the versioning workflow in `agents.md`: plan file in `meta/plans/`,
  CHANGELOG entry, version bump in `kudos/__init__.py`.
- New UI code must use Textual APIs/variables verified against the installed
  version; no `print()` or raw ANSI output.
- CI runs `pytest` and builds Linux and Windows binaries on every PR.

## AI disclosure

Most of this project, including tests and bundled presets, was written by AI
coding agents under human direction. Review code carefully and don't be
surprised by the style.
