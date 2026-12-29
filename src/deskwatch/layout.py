"""Dashboard state and layout.

Pure functions, no terminal I/O, so everything here is easy to test.
The layout is a grid (2 columns, 1 on narrow terminals). Each panel gets
a frame with clickable icons: collapse, enlarge, hide.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rich.cells import cell_len, set_cell_size
from rich.console import Console, ConsoleOptions, RenderResult
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from deskwatch import theme
from deskwatch.compact import status_text
from deskwatch.i18n import t
from deskwatch.panel import PanelWorker, render_body, safe_alert, safe_summary, sanitize

COLLAPSED_HEIGHT = 3
MIN_HEIGHT = 5
TWO_COLUMNS_FROM = 80
HEADER_FROM = 14  # terminal rows needed before the summary row is shown
HEADER_HEIGHT = 2

ICON_COLLAPSE = ("▾", "▸")  # expanded, collapsed
ICON_ENLARGE = ("□", "■")  # normal, enlarged
ICON_HIDE = "×"


@dataclass
class Hit:
    """A clickable cell range on one screen row."""

    x0: int
    x1: int  # exclusive
    y: int
    action: str  # collapse | enlarge | hide | show | select
    panel_id: str


@dataclass
class DashState:
    """What the user has arranged. All visible and expanded by default.
    """

    order: list[str]
    hidden: set[str] = field(default_factory=set)
    collapsed: set[str] = field(default_factory=set)
    enlarged: str | None = None
    selected: str | None = None
    mouse: bool = True  # False where the terminal cannot report clicks

    def __post_init__(self) -> None:
        if self.selected is None and self.order:
            self.selected = self.order[0]

    def visible(self) -> list[str]:
        ids = [i for i in self.order if i not in self.hidden]
        if self.enlarged in ids:
            return [self.enlarged]  # type: ignore[list-item]
        return ids

    def toggle_collapse(self, pid: str) -> None:
        self.collapsed ^= {pid}
        if pid in self.collapsed and self.enlarged == pid:
            self.enlarged = None

    def toggle_enlarge(self, pid: str) -> None:
        self.enlarged = None if self.enlarged == pid else pid
        self.collapsed.discard(pid)

    def hide(self, pid: str) -> None:
        if pid not in self.order:
            return
        vis = self.visible()
        self.hidden.add(pid)
        if self.enlarged == pid:
            self.enlarged = None
        if self.selected == pid:
            rest = [i for i in self.order if i not in self.hidden]
            if pid in vis and rest:
                self.selected = rest[min(vis.index(pid), len(rest) - 1)]
            else:
                self.selected = rest[0] if rest else None

    def show(self, pid: str) -> None:
        self.hidden.discard(pid)
        if self.selected is None:
            self.selected = pid

    def move_selection(self, step: int) -> None:
        vis = [i for i in self.order if i not in self.hidden]
        if not vis:
            self.selected = None
        elif self.selected in vis:
            self.selected = vis[(vis.index(self.selected) + step) % len(vis)]
        else:
            self.selected = vis[0]
        if self.enlarged is not None and self.selected is not None:
            # Only the enlarged panel is on screen: the next panel takes its place,
            # so the selection never moves to a panel that cannot be seen.
            self.enlarged = self.selected
            self.collapsed.discard(self.selected)

    def apply(self, action: str, pid: str) -> None:
        if action == "collapse":
            self.toggle_collapse(pid)
        elif action == "enlarge":
            self.toggle_enlarge(pid)
        elif action == "hide":
            self.hide(pid)
        elif action == "show":
            self.show(pid)
        if action in ("select", "collapse", "enlarge", "show") and pid not in self.hidden:
            self.selected = pid


Line = list[Segment]


def _seg(text: str, style: Style | None = None) -> Segment:
    return Segment(text, style)


def _fit(text: str, width: int) -> str:
    """Cut `text` to `width` terminal cells (wide characters count as two)."""
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, max(0, width - 1)).rstrip() + "…"


def frame(
    title: str,
    body: list[Line],
    w: int,
    h: int,
    *,
    collapsed: bool,
    enlarged: bool,
    selected: bool,
    alert: str | None = None,
) -> tuple[list[Line], dict[str, tuple[int, int]]]:
    """Draw a bordered frame. Returns lines and icon x-ranges (on row 0).

    `alert` ("warn" or "bad") colours the frame yellow or red and puts a
    warning sign before the title; the selected frame stays bold.
    """
    if alert in ("warn", "bad"):
        border = Style(color=theme.WARN if alert == "warn" else theme.BAD, bold=selected)
        title = "⚠ " + title
    elif selected:
        border = Style(color=theme.BORDER_SELECTED, bold=True)
    else:
        border = Style(color=theme.BORDER)
    c_icon = ICON_COLLAPSE[1 if collapsed else 0]
    e_icon = ICON_ENLARGE[1 if enlarged else 0]
    right = f" {c_icon} {e_icon} {ICON_HIDE} ─╮"
    left_room = w - cell_len(right) - 4
    left = "╭─ " + _fit(sanitize(title), max(1, left_room)) + " "
    fill = max(0, w - cell_len(left) - cell_len(right))
    top = left + "─" * fill + right
    base = cell_len(left) + fill
    icons = {
        "collapse": (base + 1, base + 2),
        "enlarge": (base + 3, base + 4),
        "hide": (base + 5, base + 6),
    }
    lines: list[Line] = [[_seg(top, border)]]
    inner = w - 4
    for i in range(h - 2):
        row = body[i] if i < len(body) else []
        lines.append([_seg("│ ", border), *row, _seg("│", border)])
        used = sum(s.cell_length for s in row)
        if used < inner:
            lines[-1].insert(len(lines[-1]) - 1, _seg(" " * (inner - used)))
        lines[-1].insert(len(lines[-1]) - 1, _seg(" "))
    lines.append([_seg("╰" + "─" * (w - 2) + "╯", border)])
    return lines, icons


def _blank(w: int) -> Line:
    return [_seg(" " * w)]


class Screen:
    """A rich renderable holding the composed screen lines.
    """

    def __init__(self, lines: list[Line]) -> None:
        self.lines = lines

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for i, line in enumerate(self.lines):
            yield from line
            if i < len(self.lines) - 1:
                yield Segment.line()


def compose(
    state: DashState,
    workers: dict[str, PanelWorker],
    console: Console,
    width: int,
    height: int,
) -> tuple[Screen, list[Hit]]:
    """Build the full screen and the list of clickable regions.
    """
    head_n = HEADER_HEIGHT if height >= HEADER_FROM else 0
    avail = max(1, height - 1 - head_n)  # last row is the status bar
    ids = state.visible()
    cols = 2 if width >= TWO_COLUMNS_FROM and len(ids) > 1 else 1
    rows = [ids[i : i + cols] for i in range(0, len(ids), cols)]

    # How many rows each panel needs for its content (plus the frame). A panel
    # never gets more than that, so the dashboard stays compact. An enlarged
    # panel is the exception: it takes all the room.
    def wanted(pid: str) -> int:
        if state.enlarged == pid:
            return avail
        if pid in state.collapsed:
            return COLLAPSED_HEIGHT
        w = width // cols
        natural = len(console.render_lines(
            render_body(workers[pid], w - 4, avail - 2),
            console.options.update_width(w - 4),
            pad=False,
        ))
        return natural + 2

    want = [max(MIN_HEIGHT, *(wanted(p) for p in r)) for r in rows]

    # Row heights. Collapsed-only rows are small; others share the rest.
    is_flex = [any(p not in state.collapsed for p in r) for r in rows]
    fixed = COLLAPSED_HEIGHT * is_flex.count(False)
    flex_n = is_flex.count(True)
    heights: list[int] = []
    left = max(0, avail - fixed)
    for flex, w_h in zip(is_flex, want):
        if not flex:
            heights.append(COLLAPSED_HEIGHT)
        else:
            share = left // flex_n
            h = min(max(MIN_HEIGHT, share), w_h)
            heights.append(h)
            left -= h
            flex_n -= 1

    lines: list[Line] = []
    hits: list[Hit] = []
    y = head_n
    for r, row_h in zip(rows, heights):
        cell_w = width // cols
        cells: list[list[Line]] = []
        for c, pid in enumerate(r):
            w = cell_w if c < cols - 1 else width - cell_w * (cols - 1)
            collapsed = pid in state.collapsed
            h = COLLAPSED_HEIGHT if collapsed else row_h
            worker = workers[pid]
            if collapsed:
                text = Text(_fit(sanitize(safe_summary(worker)), w - 4), style=theme.MUTED)
                body = console.render_lines(text, console.options.update_dimensions(w - 4, 1), pad=False)
            else:
                body = console.render_lines(
                    render_body(worker, w - 4, h - 2),
                    console.options.update_dimensions(w - 4, h - 2),
                    pad=False,
                )
            fl, icons = frame(
                worker.panel.display_title(),
                body,
                w,
                h,
                collapsed=collapsed,
                enlarged=state.enlarged == pid,
                selected=state.selected == pid,
                alert=safe_alert(worker),
            )
            x = c * cell_w
            for name, (x0, x1) in icons.items():
                hits.append(Hit(x + x0, x + x1, y, name, pid))
            for ry in range(h):
                hits.append(Hit(x, x + w, y + ry, "select", pid))
            fl += [_blank(w)] * (row_h - h)
            cells.append(fl)
        for i in range(row_h):
            merged: Line = []
            for cell in cells:
                merged += cell[i]
            used = sum(s.cell_length for s in merged)
            if used < width:
                merged.append(_seg(" " * (width - used)))
            lines.append(merged)
        y += row_h

    lines = lines[:avail]
    # A panel cut off at the bottom keeps no click targets below the last row shown.
    hits = [h for h in hits if h.y < head_n + avail]
    while len(lines) < avail:
        lines.append(_blank(width))
    if head_n:
        lines = _header(console, workers, ids, width) + lines

    status, status_hits = _status_bar(state, workers, width, height - 1)
    lines.append(status)
    # Specific icon hits must win over the generic "select" hit of a panel.
    hits = [h for h in hits if h.action != "select"] + [h for h in hits if h.action == "select"]
    return Screen(lines), hits + status_hits


def _header(console: Console, workers: dict[str, PanelWorker], ids: list[str], width: int) -> list[Line]:
    """The summary row: every visible panel's short status on one line."""
    parts = [p for p in (status_text(workers[pid], brief=True) for pid in ids) if p.plain]

    def join(parts: list[Text], gap: str) -> Text:
        text = Text(" ")
        for i, part in enumerate(parts):
            if i:
                text.append(gap, style=theme.FAINT)
            text.append_text(part)
        return text

    # Wide gaps when everything fits, narrow ones when the row is crowded.
    text = join(parts, "   │   ")
    if text.cell_len > width:
        text = join(parts, " │ ")
    if text.cell_len > width:
        # The end of the row will be cut: put the panels that warn first, so a warning is never the part cut off.
        level = {"bad": 0, "warn": 1}
        alerts = {pid: level.get(safe_alert(workers[pid]) or "", 2) for pid in ids}
        order = sorted((pid for pid in ids), key=lambda pid: alerts[pid])
        parts = [p for p in (status_text(workers[pid], brief=True) for pid in order) if p.plain]
        text = join(parts, " │ ")
    text.truncate(width, overflow="ellipsis")
    rule = Text("─" * width, style=theme.FAINT)
    out: list[Line] = []
    for row in (text, rule):
        line = console.render_lines(row, console.options.update_dimensions(width, 1), pad=True)[0]
        out.append(line)
    return out


def _status_bar(
    state: DashState, workers: dict[str, PanelWorker], width: int, y: int
) -> tuple[Line, list[Hit]]:
    dim = Style(color=theme.MUTED)
    chip = Style(color="#101418", bgcolor=theme.ACCENT)
    segs: list[Segment] = []
    hits: list[Hit] = []
    x = 0

    def add(text: str, style: Style | None = None) -> None:
        nonlocal x
        room = max(0, width - x)
        if cell_len(text) > room:
            text = set_cell_size(text, room)
        if text:
            segs.append(_seg(text, style))
            x += cell_len(text)

    add(t("bar.help"), dim)
    if not state.mouse:
        add(t("bar.no_mouse"), dim)
    hidden = [i for i in state.order if i in state.hidden]
    if hidden:
        add(t("bar.restore"), dim)
        for pid in hidden:
            label = f" + {sanitize(workers[pid].panel.display_title())} "
            if x + cell_len(label) > width:
                break
            hits.append(Hit(x, x + cell_len(label), y, "show", pid))
            add(label, chip)
            add(" ")
    if x < width:
        segs.append(_seg(" " * (width - x)))
    return segs, hits


def hit_test(hits: list[Hit], x: int, y: int) -> Hit | None:
    """First matching region at (x, y)."""
    for h in hits:
        if h.y == y and h.x0 <= x < h.x1:
            return h
    return None
