"""AI agents panel: token usage and limits for every supported agent.

Reads only the logs the agents already keep on this machine.
"""

from __future__ import annotations

import time

from rich.cells import cell_len
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import t
from deskwatch.charts import area_chart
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
        text = t("agents.summary", count=found)
        return text + (t("agents.summary_active", names=", ".join(active)) if active else "")

    def status(self, data: list[AgentUsage]) -> Text:
        now = time.time()
        out = Text(t("agents.status_label") + " ", style=theme.MUTED)
        shown = 0
        for a in data:
            if not a.detected or a.tokens_24h == 0:
                continue
            if shown:
                out.append("  ")
            active = a.last_event and now - a.last_event < ACTIVE_WITHIN
            out.append("● " if active else "○ ", style=theme.GOOD if active else theme.MUTED)
            out.append(f"{sanitize(a.name)} ", style=theme.TEXT)
            out.append(f"{short(a.tokens_24h)}/24h", style=theme.MUTED)
            for lim in a.limits:
                out.append(f" {lim.label} {lim.used_percent:.0f}%", style=theme.usage_color(lim.used_percent))
            shown += 1
        if not shown:
            out.append(t("agents.status_idle"), style=theme.MUTED)
        return out

    def render(self, data: list[AgentUsage], width: int, height: int) -> RenderableType:
        now = time.time()
        rows: list[Text] = []
        charted: list[tuple[int, AgentUsage]] = []  # (row index to insert after, agent)
        for a in data:
            if not a.detected:
                rows.append(Text("○ " + t("agents.not_detected", name=sanitize(a.name), where=a.where), style=theme.MUTED))
                continue
            active = a.last_event and now - a.last_event < ACTIVE_WITHIN
            head = Text()
            head.append("● " if active else "○ ", style=theme.GOOD if active else theme.MUTED)
            head.append(sanitize(a.name), style=theme.TEXT)
            rows.append(head)
            if a.tokens_7d == 0:
                if a.files:
                    hint = t("agents.no_usage", files=a.files)
                else:
                    hint = t("agents.no_activity", where=a.where)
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
                rows.append(Text("    " + t("agents.limit_prefix", note=t(a.limits_note)), style=theme.MUTED))
            if a.tokens_24h > 0:
                charted.append((len(rows), a))

        # Charts share the height that is left. With little room, drop the 7-day
        # chart first and then all charts, rather than drawing tiny ones.
        if charted:
            spare = height - len(rows) - 3  # keep room for the footer
            per_chart_overhead = 3  # title, axis labels, blank line
            kinds = 0
            for count in (2, 1):
                body = (spare - per_chart_overhead * count * len(charted)) // (count * len(charted))
                if body >= 3:
                    kinds, each = count, min(body, 12)
                    break
            if kinds:
                out: list[Text] = []
                at = {i: a for i, a in charted}
                for i, r in enumerate(rows):
                    out.append(r)
                    if i + 1 in at:
                        a = at[i + 1]
                        out.extend(_bar_chart(t("agents.chart_hour"), a.hourly, width, each, (t("agents.ago_24h"), t("agents.now"))))
                        if kinds == 2:
                            out.extend(_bar_chart(t("agents.chart_day"), a.daily, width, each, (t("agents.ago_7d"), t("agents.today"))))
                rows = out
        if height - len(rows) >= 3:
            rows.append(Text(""))
            rows.append(Text(t("agents.footer"), style=theme.MUTED))
        return Group(*_no_wrap(rows))


def _bar_chart(title: str, values: list[int], width: int, rows: int, ends: tuple[str, str]) -> list[Text]:
    """A titled column chart with start and end labels, stretched to fit the width."""
    inner = width - 4
    stretch = max(1, inner // len(values))
    chart_w = len(values) * stretch
    peak = max(values) or 1
    out = [Text(f"    {title} ({t('agents.peak', value=short(peak))})", style=theme.MUTED)]
    for line in area_chart(values, chart_w, rows, vmax=peak, color=theme.ACCENT, stretch=stretch):
        row = Text("    ")
        row.append_text(line)
        out.append(row)
    gap = max(1, chart_w - cell_len(ends[0]) - cell_len(ends[1]))
    out.append(Text("    " + ends[0] + " " * gap + ends[1], style=theme.MUTED))
    out.append(Text(""))
    return out


def _limit_row(label: str, pct: float, resets_at: float | None, now: float, width: int) -> Text:
    pct = max(0.0, min(100.0, pct))
    bar_w = max(8, min(24, width - 30))
    filled = round(bar_w * pct / 100)
    row = Text(f"    {label:<6}")
    row.append("█" * filled, style=theme.usage_color(pct))
    row.append("░" * (bar_w - filled), style=theme.FAINT)
    row.append(f" {pct:.0f}%")
    if resets_at:
        row.append("  " + t("agents.resets_in", time=until(resets_at, now)), style=theme.MUTED)
    return row


def _no_wrap(rows: list[Text]) -> list[Text]:
    """Cut long rows with an ellipsis instead of wrapping them onto more lines."""
    for row in rows:
        row.no_wrap = True
        row.overflow = "ellipsis"
    return rows
