"""AI agents panel: token usage and limits for every supported agent.

Reads only the logs the agents already keep on this machine.
"""

from __future__ import annotations

import time

from rich.cells import cell_len
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import limits, theme
from deskwatch.i18n import t
from deskwatch.panel import Panel, sanitize
from deskwatch.panels._agent_sources import AgentUsage, Limit, UsageReader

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
    rank = 20
    title = "AI agents"
    refresh_interval = 5.0

    def __init__(self) -> None:
        self._reader = UsageReader()

    def collect(self) -> list[AgentUsage]:
        return add_budgets(self._reader.read())

    def alert(self, data: list[AgentUsage]) -> str | None:
        return limits.worst(limits.level(lim.used_percent) for a in data for lim in a.limits)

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
            out.append(t("agents.per_24h", value=short(a.tokens_24h)), style=theme.MUTED)
            for lim in a.limits:
                warn = "⚠ " if limits.level(lim.used_percent) else ""
                out.append(f" {warn}{lim.label} {lim.used_percent:.0f}%", style=_limit_color(lim.used_percent))
            shown += 1
        if not shown:
            out.append(t("agents.status_idle"), style=theme.MUTED)
        return out

    def brief(self, data: list[AgentUsage]) -> Text:
        now = time.time()
        out = Text(t("agents.status_label") + " ", style=theme.MUTED)
        active = sum(1 for a in data if a.last_event and now - a.last_event < ACTIVE_WITHIN)
        total = sum(a.tokens_24h for a in data if a.detected)
        if not total:
            out.append(t("agents.status_idle"), style=theme.MUTED)
            return out
        out.append(t("agents.brief_total", value=short(total)), style=theme.TEXT)
        if active:
            out.append("  ● ", style=theme.GOOD)
            out.append(t("agents.active", count=active), style=theme.MUTED)
        for name, lim, lvl in near_limits(data):
            color = theme.BAD if lvl == limits.BAD else theme.WARN
            out.append(f"  ⚠ {sanitize(name).split(' ')[0]} {lim.label} {lim.used_percent:.0f}%", style=color)
        return out

    def render(self, data: list[AgentUsage], width: int, height: int) -> RenderableType:
        now = time.time()
        rows: list[Text] = []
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
            notes = [_limit_note(lim, now) for lim in a.limits]
            # One bar width for all of an agent's limits, so the bars line up.
            bar_w = _bar_width(width, max((cell_len(n) for n in notes), default=0))
            for lim, note in zip(a.limits, notes):
                rows.append(_limit_row(lim, note, bar_w))
            if not a.limits and a.limits_note:
                rows.append(Text("    " + t("agents.limit_prefix", note=t(a.limits_note)), style=theme.MUTED))

        if height - len(rows) >= 3:
            rows.append(Text(""))
            rows.append(Text(t("agents.footer"), style=theme.MUTED))
        return Group(*_no_wrap(rows))


def add_budgets(data: list[AgentUsage], env=None) -> list[AgentUsage]:
    """Turn the token budgets the user set (DESKWATCH_<AGENT>_BUDGET_5H/_24H)
    into limits, for agents that did not report a real limit of their own."""
    for a in data:
        if not a.detected or a.limits:
            continue
        for window, amount in limits.budgets(a.id, env).items():
            used = a.tokens_5h if window == "5h" else a.tokens_24h
            a.limits.append(Limit(window, 100.0 * used / amount, budget=True))
    return data


def near_limits(data: list[AgentUsage]) -> list[tuple[str, Limit, str]]:
    """(agent name, limit, level) for every limit at or above the warn threshold."""
    out = []
    for a in data:
        for lim in a.limits:
            lvl = limits.level(lim.used_percent)
            if lvl:
                out.append((a.name, lim, lvl))
    return out


def _limit_color(pct: float) -> str:
    """Red from the bad threshold, yellow from the warn threshold, else green."""
    lvl = limits.level(pct)
    return theme.BAD if lvl == limits.BAD else theme.WARN if lvl else theme.GOOD


def _limit_note(lim: Limit, now: float) -> str:
    """The text after a limit bar: when it resets, or that it is the user's own budget."""
    if lim.resets_at:
        return "  " + t("agents.resets_in", time=until(lim.resets_at, now))
    if lim.budget:
        return "  " + t("agents.budget")
    return ""


def _bar_width(width: int, note_len: int) -> int:
    # 4 indent + 6 label + " 100%" = 15 columns; the bar takes what the translated note leaves.
    return max(6, min(24, width - 15 - note_len))


def _limit_row(lim: Limit, note: str, bar_w: int) -> Text:
    pct = max(0.0, min(100.0, lim.used_percent))
    filled = round(bar_w * pct / 100)
    row = Text(f"    {lim.label:<6}")
    row.append("█" * filled, style=_limit_color(pct))
    row.append("░" * (bar_w - filled), style=theme.FAINT)
    row.append(f" {lim.used_percent:>3.0f}%", style=_limit_color(pct) if limits.level(pct) else None)
    if note:
        row.append(note, style=theme.MUTED)
    return row


def _no_wrap(rows: list[Text]) -> list[Text]:
    """Cut long rows with an ellipsis instead of wrapping them onto more lines."""
    for row in rows:
        row.no_wrap = True
        row.overflow = "ellipsis"
    return rows
