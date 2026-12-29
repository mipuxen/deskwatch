"""Compact modes: a one-line status and a small live strip.

Both reuse the panels' `status()` text, so a new panel shows up here
without extra work. They are read-only like everything else.
"""

from __future__ import annotations

import time

from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.text import Text

from deskwatch import theme
from deskwatch.panel import PanelWorker, sanitize

SEPARATOR = " │ "


def warm_up(workers: dict[str, PanelWorker]) -> None:
    """Collect every panel once, and a second time only where a value needs two
    readings (CPU percent). Git, GitHub and the logs are not read twice."""
    for w in workers.values():
        w.collect_once()
    again = [w for w in workers.values() if w.panel.needs_two_samples]
    if again:
        time.sleep(0.25)
    for w in again:
        w.collect_once()


def status_text(worker: PanelWorker, brief: bool = False) -> Text:
    snap = worker.snapshot
    if snap.data is None:
        return Text(snap.error or "loading…", style=theme.MUTED)
    try:
        value = worker.panel.brief(snap.data) if brief else worker.panel.status(snap.data)
    except Exception as exc:  # noqa: BLE001 - one panel must not break the line
        return Text(f"{type(exc).__name__}", style=theme.BAD)
    if isinstance(value, Text) and value.plain == sanitize(value.plain):
        return value
    return Text(sanitize(value.plain if isinstance(value, Text) else value))


def status_line(workers: dict[str, PanelWorker]) -> str:
    """Plain one-line status without colors, for tmux and shell prompts."""
    parts = [status_text(w).plain for w in workers.values()]
    return SEPARATOR.join(p for p in parts if p)


def strip(workers: dict[str, PanelWorker], width: int) -> RenderableType:
    """One colored row per panel, cut to the terminal width."""
    rows = []
    for w in workers.values():
        row = status_text(w)
        row.truncate(width, overflow="ellipsis")
        rows.append(row)
    return Group(*rows)


def run_strip(console: Console, workers: dict[str, PanelWorker]) -> int:
    """Live strip in the normal screen. Ctrl+C quits and clears it."""
    for w in workers.values():
        w.start()
    try:
        with Live(console=console, transient=True, auto_refresh=False) as live:
            while True:
                live.update(strip(workers, console.width), refresh=True)
                time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    finally:
        for w in workers.values():
            w.stop()
