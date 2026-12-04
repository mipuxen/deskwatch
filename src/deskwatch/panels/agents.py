"""AI agents panel: token usage and limits for every supported agent.

Reads only the logs the agents already keep on this machine.
"""

from __future__ import annotations

import time

from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.panel import Panel, sanitize
from deskwatch.panels._agent_sources import AgentUsage, UsageReader

ACTIVE_WITHIN = 300  # seconds since the last event to count an agent as active


def short(n: int) -> str:
    """Compact token count: 950, 12.3k, 4.5M."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def until(epoch: float, now: float) -> str:
    secs = max(0, int(epoch - now))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    return f"{d}d {h}h" if d else f"{h}h {rem // 60}m"


class AgentsPanel(Panel):
    id = "agents"
    title = "AI agents"
    refresh_interval = 5.0

    def __init__(self) -> None:
        self._reader = UsageReader()

    def collect(self) -> list[AgentUsage]:
        return self._reader.read()

    def summary(self, data: list[AgentUsage]) -> str:
        active = [a.name for a in data if a.last_event and time.time() - a.last_event < ACTIVE_WITHIN]
        found = sum(1 for a in data if a.detected)
        return f"{found} detected" + (f", active: {', '.join(active)}" if active else "")

    def render(self, data: list[AgentUsage], width: int, height: int) -> RenderableType:
        now = time.time()
        rows: list[Text] = []
        for a in data:
            if not a.detected:
                rows.append(Text(f"○ {sanitize(a.name)}  not detected", style=theme.MUTED))
                continue
            active = a.last_event and now - a.last_event < ACTIVE_WITHIN
            head = Text()
            head.append("● " if active else "○ ", style=theme.GOOD if active else theme.MUTED)
            head.append(sanitize(a.name), style=theme.TEXT)
            rows.append(head)
            if a.tokens_7d == 0:
                if a.files:
                    hint = f"no token usage found in {a.files} recent log file(s)"
                else:
                    hint = f"no activity in the last 7 days ({a.where})"
                rows.append(Text(f"    {hint}", style=theme.MUTED))
                continue
            usage = Text("    ")
            for label, value in (("5h", a.tokens_5h), ("24h", a.tokens_24h), ("7d", a.tokens_7d)):
                usage.append(f"{label} ", style=theme.MUTED)
                usage.append(f"{short(value):>7}   ", style=theme.TEXT)
            rows.append(usage)
            for lim in a.limits:
                rows.append(_limit_row(lim.label, lim.used_percent, lim.resets_at, now, width))
            if not a.limits and a.limits_note:
                rows.append(Text(f"    limit: {a.limits_note}", style=theme.MUTED))
        return Group(*rows)


def _limit_row(label: str, pct: float, resets_at: float | None, now: float, width: int) -> Text:
    pct = max(0.0, min(100.0, pct))
    bar_w = max(8, min(24, width - 30))
    filled = round(bar_w * pct / 100)
    t = Text(f"    {label:<6}")
    t.append("█" * filled, style=theme.usage_color(pct))
    t.append("░" * (bar_w - filled), style=theme.FAINT)
    t.append(f" {pct:.0f}%")
    if resets_at:
        t.append(f"  resets in {until(resets_at, now)}", style=theme.MUTED)
    return t
