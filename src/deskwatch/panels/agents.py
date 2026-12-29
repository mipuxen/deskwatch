"""AI agents panel: token usage and limits for every supported agent.

Reads only the logs the agents already keep on this machine.
"""

from __future__ import annotations

import time

from rich.cells import cell_len, set_cell_size
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import limits, theme
from deskwatch.i18n import span, t
from deskwatch.i18n import window as window_label
from deskwatch.panel import Panel, sanitize
from deskwatch.panels._agent_sources import AgentUsage, Limit, shared_reader

ACTIVE_WITHIN = 300  # seconds since the last event to count an agent as active


def short(n: int) -> str:
    """Compact token count: 950, 12.3k, 4.5M."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)


def until(epoch: float, now: float) -> str:
    return span(epoch - now)


class AgentsPanel(Panel):
    id = "agents"
    rank = 20
    title = "AI agents"
    refresh_interval = 5.0

    def __init__(self) -> None:
        self._reader = shared_reader()

    def collect(self) -> list[AgentUsage]:
        return add_budgets(self._reader.read(max_age=self.refresh_interval - 1))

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
                out.append(f" {warn}{window_label(lim.label)} {lim.used_percent:.0f}%", style=_limit_color(lim.used_percent))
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
            out.append(f"  ⚠ {sanitize(name).split(' ')[0]} {window_label(lim.label)} {lim.used_percent:.0f}%", style=color)
        return out

    def render(self, data: list[AgentUsage], width: int, height: int) -> RenderableType:
        now = time.time()
        # One block of rows per agent. Hints (rows that only explain) can be
        # dropped when the panel is short, so the limits stay in view.
        blocks: list[tuple[bool, list[tuple[Text, bool]]]] = []
        for a in data:
            block: list[tuple[Text, bool]] = []
            warn = any(limits.level(lim.used_percent) for lim in a.limits)
            blocks.append((warn, block))
            if not a.detected:
                missing = t("agents.not_detected", name=sanitize(a.name), where=a.where)
                block.append((Text("○ " + missing, style=theme.MUTED), False))
                continue
            active = a.last_event and now - a.last_event < ACTIVE_WITHIN
            head = Text()
            head.append("● " if active else "○ ", style=theme.GOOD if active else theme.MUTED)
            head.append(sanitize(a.name), style=theme.TEXT)
            block.append((head, False))
            if a.tokens_7d == 0:
                if a.files:
                    hint = t("agents.no_usage", files=a.files)
                else:
                    hint = t("agents.no_activity", where=a.where)
                block.append((Text(f"    {hint}", style=theme.MUTED), True))
                continue
            usage = Text("    ")
            for label, value in (("5h", a.tokens_5h), ("24h", a.tokens_24h), ("7d", a.tokens_7d)):
                usage.append(f"{window_label(label)} ", style=theme.MUTED)
                usage.append(f"{short(value):>7}   ", style=theme.TEXT)
            block.append((usage, False))
            notes = [_limit_note(lim, now) for lim in a.limits]
            # One label and bar width for all of an agent's limits, so the bars line up.
            label_w = max([6] + [cell_len(window_label(lim.label)) + 1 for lim in a.limits])
            bar_w = _bar_width(width, label_w, max((cell_len(n) for n in notes), default=0))
            for lim, note in zip(a.limits, notes):
                block.append((_limit_row(lim, note, label_w, bar_w), False))
            if not a.limits and a.limits_note:
                block.append((Text("    " + t("agents.limit_prefix", note=t(a.limits_note)), style=theme.MUTED), True))
        rows = _fit_blocks(blocks, height)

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


def _bar_width(width: int, label_w: int, note_len: int) -> int:
    # 4 indent + label + " 100%"; the bar takes what the translated label and note leave.
    return max(6, min(24, width - 4 - label_w - 5 - note_len))


def _limit_row(lim: Limit, note: str, label_w: int, bar_w: int) -> Text:
    pct = max(0.0, min(100.0, lim.used_percent))
    filled = round(bar_w * pct / 100)
    row = Text("    " + set_cell_size(window_label(lim.label), label_w))
    row.append("█" * filled, style=_limit_color(pct))
    row.append("░" * (bar_w - filled), style=theme.FAINT)
    row.append(f" {lim.used_percent:>3.0f}%", style=_limit_color(pct) if limits.level(pct) else None)
    if note:
        row.append(note, style=theme.MUTED)
    return row


def _fit_blocks(blocks: list[tuple[bool, list[tuple[Text, bool]]]], height: int) -> list[Text]:
    """Rows of all agents for a panel `height` rows high. When they do not fit,
    hints are left out first; then agents close to a limit move to the top, so
    the bars behind a warning are never the part that is cut off."""
    rows = [row for _, block in blocks for row, _ in block]
    if len(rows) <= height:
        return rows
    rows = [row for _, block in blocks for row, hint in block if not hint]
    if len(rows) <= height:
        return rows
    ordered = [b for b in blocks if b[0]] + [b for b in blocks if not b[0]]
    return [row for _, block in ordered for row, hint in block if not hint]


def _no_wrap(rows: list[Text]) -> list[Text]:
    """Cut long rows with an ellipsis instead of wrapping them onto more lines."""
    for row in rows:
        row.no_wrap = True
        row.overflow = "ellipsis"
    return rows
