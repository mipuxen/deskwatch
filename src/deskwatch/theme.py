"""Colours.

Explicit hex values, so the look does not depend on the terminal palette.
"""

TEXT = "#c8ccd4"
MUTED = "#6b7280"
FAINT = "#3b4252"  # empty part of a bar / bandning bo'sh qismi
ACCENT = "#5fd7ff"
VIOLET = "#b392f0"
GOOD = "#5fd787"
WARN = "#ffd75f"
BAD = "#ff6b6b"
BORDER = "#4b5263"
BORDER_SELECTED = "#5fd7ff"


def usage_color(percent: float) -> str:
    """Green below 60%, yellow below 85%, else red.
    """
    return GOOD if percent < 60 else WARN if percent < 85 else BAD
