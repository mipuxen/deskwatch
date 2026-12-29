"""Today panel: one line about today's work.

How many commits you made today (in the repos the git panel watches) and
how many tokens your AI agents used since midnight. Read-only and local:
it runs `git log` and reads the agents' own log files, nothing else.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import t
from deskwatch.panel import Panel, sanitize
from deskwatch.panels._agent_sources import local_midnight, shared_reader
from deskwatch.panels.agents import short
from deskwatch.panels.git import GIT_TIMEOUT, SCAN_EVERY, _git, default_roots, find_repos, time_left

READ_BUDGET = 3.0  # seconds one refresh may spend on git


@dataclass
class TodayData:
    commits: int = 0
    repos: int = 0  # repos with at least one commit today
    tokens: int = 0
    by_agent: list[tuple[str, int]] = field(default_factory=list)  # (name, tokens), most first
    by_repo: list[tuple[str, int]] = field(default_factory=list)  # (repo name, commits), most first
    git_missing: bool = False
    no_email: int = 0  # repos skipped because git has no user.email for them


def commits_today(path: Path, since: float, deadline: float | None = None) -> int | None:
    """Your commits on local branches since `since` (your = git's user.email).

    None when git has no user.email for the repo: without it there is no telling
    your commits from everyone else's, so none are counted.
    """
    def left() -> float:
        return GIT_TIMEOUT if deadline is None else time_left(deadline)

    try:
        email = _git(path, "config", "user.email", timeout=left()).strip()
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        email = ""
    if not email:
        return None
    out = _git(path, "log", "--branches", "--no-merges", "--fixed-strings",
               f"--since=@{int(since)}", "--format=%at", f"--author=<{email}>", timeout=left())
    # --since looks at the commit date; a rebased old commit is not new work, so check the author date too.
    return sum(1 for line in out.splitlines() if line.strip().isdigit() and int(line) >= since)


class TodayPanel(Panel):
    id = "today"
    title = "Today"
    rank = 15
    refresh_interval = 30.0

    def __init__(self) -> None:
        self._roots = default_roots()
        self._paths: list[Path] = []
        self._scanned = 0.0
        self._counts: dict[Path, int | None] = {}
        self._read_at: dict[Path, float] = {}  # path -> when its count was last read
        self._day = 0.0  # the midnight the counts belong to
        # The same reader as the agents panel: the logs are read once for both.
        self._reader = shared_reader()

    def collect(self) -> TodayData:
        now = time.time()
        data = TodayData()
        usage = [a for a in self._reader.read(max_age=self.refresh_interval) if a.detected and a.tokens_today]
        usage.sort(key=lambda a: a.tokens_today, reverse=True)
        data.by_agent = [(a.name, a.tokens_today) for a in usage]
        data.tokens = sum(n for _, n in data.by_agent)

        if shutil.which("git") is None:
            data.git_missing = True
            return data
        mono = time.monotonic()
        if mono - self._scanned > SCAN_EVERY or not self._paths:
            self._paths = find_repos(self._roots)
            self._scanned = mono
        since = local_midnight(now)
        if since != self._day:
            # A new day: yesterday's counts must not show as today's while repos are re-read.
            self._day, self._counts, self._read_at = since, {}, {}
        deadline = mono + READ_BUDGET
        # Repos that waited longest go first, so a long list is read in turns, never only its start.
        for path in sorted(self._paths, key=lambda p: self._read_at.get(p, 0.0)):
            self._read_at[path] = time.monotonic()
            try:
                self._counts[path] = commits_today(path, since, deadline)
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                pass
            if time.monotonic() > deadline:
                break  # the rest keep their last count until the next refresh
        self._counts = {p: n for p, n in self._counts.items() if p in self._paths}
        self._read_at = {p: n for p, n in self._read_at.items() if p in self._paths}
        data.no_email = sum(1 for n in self._counts.values() if n is None)
        data.commits = sum(n for n in self._counts.values() if n)
        data.repos = sum(1 for n in self._counts.values() if n)
        data.by_repo = sorted(((p.name, n) for p, n in self._counts.items() if n), key=lambda x: -x[1])
        return data

    def summary(self, data: TodayData) -> str:
        return self.status(data).plain

    def status(self, data: TodayData) -> Text:
        out = Text(t("today.status_label") + " ", style=theme.MUTED)
        out.append(f"{data.commits} ", style=theme.TEXT)
        out.append(t("today.commits", count=data.commits), style=theme.MUTED)
        out.append(f"  {short(data.tokens)} ", style=theme.TEXT)
        out.append(t("today.tokens_short"), style=theme.MUTED)
        return out

    def render(self, data: TodayData, width: int, height: int) -> RenderableType:
        """One line with the totals; below it, the details when there is room."""
        line = Text()
        line.append(f"{data.commits} ", style=theme.ACCENT)
        if data.git_missing:
            line.append(t("today.commits", count=data.commits) + " (" + t("git.no_git") + ")", style=theme.MUTED)
        else:
            line.append(t("today.commits", count=data.commits) + t("today.in_repos", count=data.repos), style=theme.MUTED)
            if data.no_email:
                line.append(t("today.no_email", count=data.no_email), style=theme.WARN)
        line.append("   ·   ", style=theme.FAINT)
        line.append(short(data.tokens), style=theme.ACCENT)
        line.append(" " + t("today.tokens"), style=theme.MUTED)
        rows = [line]
        details = [(sanitize(name), str(n), t("today.commits", count=n)) for name, n in data.by_repo[:5]]
        details += [(sanitize(name), short(n), t("today.tokens")) for name, n in data.by_agent]
        if details and height >= 3:
            rows.append(Text(""))
            name_w = min(22, max(cell_len(d[0]) for d in details) + 2)
            for name, value, unit in details[: height - 2]:
                row = Text("  " + set_cell_size(name, name_w), style=theme.TEXT)
                row.append(f"{value:>7} ", style=theme.ACCENT)
                row.append(unit, style=theme.MUTED)
                rows.append(row)
        for row in rows:
            row.no_wrap = True
            row.overflow = "ellipsis"
        return Group(*rows)
