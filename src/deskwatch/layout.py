"""Dashboard state and layout.

EN: Pure functions, no terminal I/O, so everything here is easy to test.
    The layout is a grid (2 columns, 1 on narrow terminals). Each panel gets
    a frame with clickable icons: collapse, enlarge, hide.
UZ: Sof funksiyalar, terminal kirish-chiqishi yo'q, shuning uchun hammasini
    sinash oson. Maket katak (2 ustun, tor terminalda 1 ustun). Har panelda
    bosiladigan belgilar bor: yig'ish, kattalashtirish, yashirish.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from rich.console import Console, ConsoleOptions, RenderResult
from rich.segment import Segment
from rich.style import Style
from rich.text import Text

from deskwatch import theme
from deskwatch.panel import PanelWorker, render_body, safe_summary, sanitize

COLLAPSED_HEIGHT = 3
MIN_HEIGHT = 5
TWO_COLUMNS_FROM = 80

# EN: Icons in the title bar. UZ: Sarlavhadagi belgilar.
ICON_COLLAPSE = ("▾", "▸")  # expanded, collapsed
ICON_ENLARGE = ("□", "■")  # normal, enlarged
ICON_HIDE = "×"


@dataclass
class Hit:
    """EN: A clickable cell range on one screen row. UZ: Bir qatordagi bosiladigan joy."""

    x0: int
    x1: int  # exclusive
    y: int
    action: str  # collapse | enlarge | hide | show | select
    panel_id: str


@dataclass
class DashState:
    """EN: What the user has arranged. All visible and expanded by default.
    UZ: Foydalanuvchi sozlagan holat. Standart: hammasi ko'rinadigan va ochiq.
    """

    order: list[str]
    hidden: set[str] = field(default_factory=set)
    collapsed: set[str] = field(default_factory=set)
    enlarged: str | None = None
    selected: str | None = None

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
    return text if len(text) <= width else text[: max(0, width - 1)] + "…"


def frame(
    title: str,
    body: list[Line],
    w: int,
    h: int,
    *,
    collapsed: bool,
    enlarged: bool,
    selected: bool,
) -> tuple[list[Line], dict[str, tuple[int, int]]]:
    """EN: Draw a bordered frame. Returns lines and icon x-ranges (on row 0).
    UZ: Chegarali ramka chizadi. Qatorlar va belgilarning x oralig'ini qaytaradi.
    """
    border = Style(color=theme.BORDER_SELECTED, bold=True) if selected else Style(color=theme.BORDER)
    c_icon = ICON_COLLAPSE[1 if collapsed else 0]
    e_icon = ICON_ENLARGE[1 if enlarged else 0]
    right = f" {c_icon} {e_icon} {ICON_HIDE} ─╮"
    left_room = w - len(right) - 4
    left = "╭─ " + _fit(sanitize(title), max(1, left_room)) + " "
    fill = max(0, w - len(left) - len(right))
    top = left + "─" * fill + right
    base = len(left) + fill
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
    """EN: A rich renderable holding the composed screen lines.
    UZ: Tayyor ekran qatorlarini ushlab turuvchi rich renderable.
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
    """EN: Build the full screen and the list of clickable regions.
    UZ: To'liq ekranni va bosiladigan joylar ro'yxatini quradi.
    """
    avail = max(1, height - 1)  # last row is the status bar
    ids = state.visible()
    cols = 2 if width >= TWO_COLUMNS_FROM and len(ids) > 1 else 1
    rows = [ids[i : i + cols] for i in range(0, len(ids), cols)]

    # EN: Row heights. Collapsed-only rows are small; others share the rest.
    # UZ: Qator balandliklari. Faqat yig'ilgan qatorlar kichik; qolganlari bo'lishadi.
    is_flex = [any(p not in state.collapsed for p in r) for r in rows]
    fixed = COLLAPSED_HEIGHT * is_flex.count(False)
    flex_n = is_flex.count(True)
    heights: list[int] = []
    left = max(0, avail - fixed)
    for flex in is_flex:
        if not flex:
            heights.append(COLLAPSED_HEIGHT)
        else:
            share = left // flex_n
            heights.append(max(MIN_HEIGHT, share))
            left -= share
            flex_n -= 1

    lines: list[Line] = []
    hits: list[Hit] = []
    y = 0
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
                worker.panel.title,
                body,
                w,
                h,
                collapsed=collapsed,
                enlarged=state.enlarged == pid,
                selected=state.selected == pid,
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
    while len(lines) < avail:
        lines.append(_blank(width))

    status, status_hits = _status_bar(state, workers, width, avail)
    lines.append(status)
    # EN: Specific icon hits must win over the generic "select" hit of a panel.
    # UZ: Belgi bosilishi panelning umumiy "select" bosilishidan ustun bo'lishi kerak.
    hits = [h for h in hits if h.action != "select"] + [h for h in hits if h.action == "select"]
    return Screen(lines), hits + status_hits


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
        text = text[: max(0, width - x)]
        if text:
            segs.append(_seg(text, style))
            x += len(text)

    add(" q quit · Tab select · c collapse · f enlarge · x hide ", dim)
    hidden = [i for i in state.order if i in state.hidden]
    if hidden:
        add(" restore: ", dim)
        for pid in hidden:
            label = f" + {sanitize(workers[pid].panel.title)} "
            if x + len(label) > width:
                break
            hits.append(Hit(x, x + len(label), y, "show", pid))
            add(label, chip)
            add(" ")
    if x < width:
        segs.append(_seg(" " * (width - x)))
    return segs, hits


def hit_test(hits: list[Hit], x: int, y: int) -> Hit | None:
    """EN: First matching region at (x, y). UZ: (x, y) dagi birinchi mos joy."""
    for h in hits:
        if h.y == y and h.x0 <= x < h.x1:
            return h
    return None
