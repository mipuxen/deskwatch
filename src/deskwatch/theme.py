"""Colours.

EN: Explicit hex values, so the look does not depend on the terminal palette.
UZ: Aniq hex ranglar, shuning uchun ko'rinish terminal palitrasiga bog'liq emas.
"""

TEXT = "#c8ccd4"
MUTED = "#6b7280"
FAINT = "#2f3441"  # empty part of a bar / bandning bo'sh qismi
ACCENT = "#5fd7ff"
GOOD = "#5fd787"
WARN = "#ffd75f"
BAD = "#ff6b6b"
BORDER = "#4b5263"
BORDER_SELECTED = "#5fd7ff"


def usage_color(percent: float) -> str:
    """EN: Green below 60%, yellow below 85%, else red.
    UZ: 60% gacha yashil, 85% gacha sariq, undan keyin qizil.
    """
    return GOOD if percent < 60 else WARN if percent < 85 else BAD
