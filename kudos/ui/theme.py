"""The KUDOS color theme.

Only fields supported by Textual 8's Theme constructor are used; the full
variable map ($panel, $surface, $boost, ...) is derived at app runtime.
"""

from __future__ import annotations

from textual.theme import Theme

KUDOS_THEME = Theme(
    name="kudos",
    primary="#e8a33d",  # warm amber
    secondary="#7fb069",  # moss green
    accent="#4ecdc4",  # teal
    warning="#e8c547",
    error="#e05c5c",
    success="#7fb069",
    background="#191423",
    surface="#221c31",
    panel="#2a2340",
    boost="#3d3457",
    dark=True,
)