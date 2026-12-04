"""Small text charts for panels: sparklines and filled area charts."""

from __future__ import annotations

from typing import Optional, Sequence

from rich.text import Text

from deskwatch import theme

BLOCKS = " ▁▂▃▄▅▆▇█"

Number = Optional[float]


def _fit(values: Sequence[Number], width: int) -> list[Number]:
    """Keep the newest `width` values; pad the left with gaps when short."""
    vals = list(values)[-width:] if width > 0 else []
    return [None] * (width - len(vals)) + vals


def spread(values: Sequence[Number], width: int) -> list[Number]:
    """Stretch a short series across `width` points by linear interpolation.

    A series that is already `width` long or longer is cut to its newest
    `width` points instead, so a long-running chart scrolls normally.
    """
    vals = [v for v in values if v is not None]
    if width <= 0 or not vals:
        return [None] * max(width, 0)
    if len(vals) >= width:
        return vals[-width:]
    if len(vals) == 1:
        return [vals[0]] * width
    out: list[Number] = []
    last = len(vals) - 1
    for i in range(width):
        pos = i * last / (width - 1) if width > 1 else 0
        lo = int(pos)
        hi = min(lo + 1, last)
        out.append(vals[lo] + (vals[hi] - vals[lo]) * (pos - lo))
    return out


def blend(color: str, other: str, amount: float) -> str:
    """Mix two #rrggbb colors; amount 0 gives `color`, 1 gives `other`."""
    a = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * amount):02x}" for x, y in zip(a, b))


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


def area_chart(
    values: Sequence[Number],
    width: int,
    height: int,
    vmax: float = 100.0,
    color: str | None = None,
    stretch: int = 1,
    smooth: bool = False,
    soft_body: bool = False,
) -> list[Text]:
    """A filled column chart, `height` rows tall, newest value on the right.

    `stretch` repeats every value across several columns so short series
    (for example 24 hours) still fill a wide panel. `smooth` instead
    interpolates the series to the full width. With `soft_body` only the
    top cell of each column is bright and the fill below it is dimmed, so
    a high, flat series does not turn into a solid block.
    """
    stretch = max(1, stretch)
    if smooth:
        cols = spread(values, width)
    else:
        cols = []
        for v in values:
            cols.extend([v] * stretch)
        cols = _fit(cols, width)
    rows: list[Text] = []
    for r in range(height):  # r = 0 is the top row
        row = Text()
        floor = (height - 1 - r) * 8  # eighths covered by the rows below this one
        for v in cols:
            if v is None or vmax <= 0:
                row.append(" ")
                continue
            total = max(0.0, min(1.0, v / vmax)) * height * 8
            if v > 0 and total < 1:
                total = 1
            fill = int(max(0, min(8, round(total - floor))))
            style = color or theme.usage_color(100 * v / vmax)
            if soft_body and fill == 8:
                style = blend(style, theme.FAINT, 0.72)
            row.append(BLOCKS[fill] if fill else " ", style=style)
        rows.append(row)
    return rows
