"""Allow running KUDOS with `python3 -m kudos` or the `kudos` console script."""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from kudos import __version__
from kudos.ui.app import KudosApp


def main(argv: Sequence[str] | None = None) -> int:
    """Run the KUDOS TUI, or handle `--version` / `--help`."""
    parser = argparse.ArgumentParser(
        prog="kudos",
        description="A local AI companion chat TUI built on OpenAI-compatible endpoints.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"kudos {__version__}",
    )
    parser.parse_args(argv)
    KudosApp().run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
