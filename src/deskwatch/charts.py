"""Small text charts for panels: one-row sparklines."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Optional

from rich.text import Text

from deskwatch import theme

BLOCKS = " ▁▂▃▄▅▆▇█"

Number = Optional[float]


def _fit(values: Sequence[Number], width: int) -> list[Number]:
    """Keep the newest `width` values; pad the left with gaps when short."""
    vals = list(values)[-width:] if width > 0 else []
    return [None] * (width - len(vals)) + vals


def sparkline(values: Sequence[Number], width: int, vmax: float = 100.0, color_by_value: bool = True) -> Text:
    """One row of blocks. `None` is drawn as a gap."""
    out = Text()
    for v in _fit(values, width):
        if v is None:
            out.append(" ")
            continue
        level = max(0, min(8, round(8 * v / vmax))) if vmax > 0 else 0
        level = max(level, 1)  # even an idle core shows a thin mark
        color = theme.usage_color(100 * v / vmax) if color_by_value and vmax > 0 else theme.ACCENT
        out.append(BLOCKS[level], style=color)
    return out
