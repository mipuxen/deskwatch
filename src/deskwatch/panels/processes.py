"""Processes panel: the programs using the most CPU and memory right now.

Read-only and local. It only reads the process list the operating system
already shows; it never stops, signals or changes a process.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.cells import set_cell_size
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import t
from deskwatch.panel import Panel, sanitize
from deskwatch.panels._procs import ProcInfo, ProcSampler, short_bytes

TOP_N = 6
NAME_WIDTH = 18


@dataclass
class ProcessesData:
    top: list[ProcInfo]  # busiest first
    count: int  # processes that could be read
    biggest: ProcInfo | None = None  # most memory, when it is not already in `top`


def pick_top(procs: list[ProcInfo], n: int = TOP_N) -> ProcessesData:
    """The `n` busiest processes (CPU, then memory), plus the biggest one by memory."""
    busy = sorted(procs, key=lambda p: (p.cpu, p.rss), reverse=True)[:n]
    biggest = max(procs, key=lambda p: p.rss, default=None)
    if biggest is not None and any(p.pid == biggest.pid for p in busy):
        biggest = None
    return ProcessesData(busy, len(procs), biggest)


class ProcessesPanel(Panel):
    id = "processes"
    title = "Processes"
    rank = 50
    refresh_interval = 3.0
    needs_two_samples = True

    def __init__(self) -> None:
        self._sampler = ProcSampler()

    def collect(self) -> ProcessesData:
        return pick_top(self._sampler.sample())

    def summary(self, data: ProcessesData) -> str:
        if not data.top:
            return t("processes.none")
        top = data.top[0]
        return t("processes.summary", count=data.count, name=sanitize(top.name), cpu=f"{top.cpu:.0f}")

    def status(self, data: ProcessesData) -> Text:
        out = Text(t("processes.status_label") + " ", style=theme.MUTED)
        if not data.top:
            out.append(t("processes.none"), style=theme.MUTED)
            return out
        top = data.top[0]
        out.append(f"{sanitize(top.name)} ", style=theme.TEXT)
        out.append(f"{top.cpu:.0f}%", style=theme.usage_color(top.cpu))
        return out

    def brief(self, data: ProcessesData) -> str:
        return ""  # the system panel already puts CPU in the summary row

    def render(self, data: ProcessesData, width: int, height: int) -> RenderableType:
        if not data.top:
            return Text(t("processes.none"), style=theme.MUTED)
        name_w = max(8, min(NAME_WIDTH, width - 22))
        head = Text(set_cell_size(t("processes.name"), name_w + 2), style=theme.MUTED)
        head.append(f"{'CPU':>6}  {'RAM':>6}", style=theme.MUTED)
        rows = [head]
        room = max(1, height - 1)
        for p in data.top[:room]:
            rows.append(_row(p, name_w))
        if data.biggest is not None and height - len(rows) >= 1:
            rows.append(_row(data.biggest, name_w))
        if height - len(rows) >= 3:
            rows.append(Text(""))
            rows.append(Text(t("processes.footer", count=data.count), style=theme.MUTED))
        for row in rows:
            row.no_wrap = True
            row.overflow = "ellipsis"
        return Group(*rows)


def _row(p: ProcInfo, name_w: int) -> Text:
    row = Text(set_cell_size(sanitize(p.name) or "?", name_w) + "  ", style=theme.TEXT)
    row.append(f"{p.cpu:>5.0f}%", style=theme.usage_color(min(100.0, p.cpu)))
    row.append(f"  {short_bytes(p.rss):>6}", style=theme.ACCENT)
    return row
