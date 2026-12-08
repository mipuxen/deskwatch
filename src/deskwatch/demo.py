"""Demo mode: made-up data, so deskwatch can be tried (or screenshotted)
without any agent logs. Nothing is read from the machine in this mode.
"""

from __future__ import annotations

import math
import time

from deskwatch.panel import Panel
from deskwatch.panels._agent_sources import AgentUsage, Limit
from deskwatch.panels._procs import ProcInfo
from deskwatch.panels.agents import AgentsPanel
from deskwatch.panels.git import GitData, GitPanel, RepoInfo
from deskwatch.panels.github import GitHubData, GitHubPanel, PullRequest
from deskwatch.panels.processes import ProcessesPanel, pick_top
from deskwatch.panels.servers import Listener, ServersData, ServersPanel
from deskwatch.panels.system import SystemPanel, SystemStats
from deskwatch.panels.today import TodayData, TodayPanel


def _wave(t: float, period: float, low: float, high: float, phase: float = 0.0) -> float:
    return low + (high - low) * (0.5 + 0.5 * math.sin(2 * math.pi * t / period + phase))


class DemoSystemPanel(SystemPanel):
    """System panel fed by smooth, repeating fake load."""

    @staticmethod
    def _cpu(t: float) -> float:
        return min(98.0, _wave(t, 37, 12, 55) + _wave(t, 7, 0, 25, 1.3))

    @staticmethod
    def _mem(t: float) -> float:
        return _wave(t, 150, 44, 68) + _wave(t, 23, 0, 4)

    def collect(self) -> SystemStats:
        t = time.time()
        cpu, mem = self._cpu(t), self._mem(t)
        gib = 2**30
        cores = [min(100.0, max(0.0, cpu + _wave(t, 5 + i, -25, 30, i))) for i in range(8)]
        return SystemStats(
            cpu_percent=cpu,
            mem_total=16 * gib,
            mem_used=int(16 * gib * mem / 100),
            disk_total=512 * gib,
            disk_used=int(512 * gib * 0.43),
            load=(cpu / 25, cpu / 28, cpu / 32),
            uptime=3 * 86400 + 5 * 3600,
            cores=cores,
        )


class DemoAgentsPanel(AgentsPanel):
    """Agents panel with three agents that look busy."""

    def __init__(self) -> None:
        pass  # no log reader: demo mode never touches the disk

    def collect(self) -> list[AgentUsage]:
        now = time.time()

        def hours(scale: int, seed: float) -> list[int]:
            # Quiet at night, busy in the day, never zero, a little uneven.
            return [int(scale * (_wave(i, 24, 0.12, 1.0, seed) * 0.8 + _wave(i, 5, 0, 0.35, seed * 2))) for i in range(24)]

        def days(scale: int, seed: float) -> list[int]:
            return [int(scale * _wave(i, 4.5, 0.25, 1.0, seed)) for i in range(7)]

        claude_h, codex_h, gemini_h = hours(240_000, 0.5), hours(90_000, 2.0), hours(40_000, 4.0)
        return [
            AgentUsage("claude", "Claude Code", True, sum(claude_h[-5:]), sum(claude_h), sum(days(1_900_000, 1.0)),
                       now - 20, hourly=claude_h, daily=days(1_900_000, 1.0),
                       limits_note="agents.plan_limit", files=12),
            AgentUsage("codex", "Codex CLI", True, sum(codex_h[-5:]), sum(codex_h), sum(days(700_000, 2.0)),
                       now - 90, hourly=codex_h, daily=days(700_000, 2.0), files=5,
                       limits=[Limit("5h", 82.0, now + 3 * 3600 + 600), Limit("7d", 12.0, now + 4 * 86400)]),
            AgentUsage("gemini", "Gemini CLI", True, sum(gemini_h[-5:]), sum(gemini_h), sum(days(300_000, 4.0)),
                       now - 7200, hourly=gemini_h, daily=days(300_000, 4.0),
                       limits_note="agents.plan_limit", files=3),
        ]


class DemoGitPanel(GitPanel):
    """Git panel with made-up repos: no folder is scanned and git is never run."""

    def __init__(self) -> None:
        pass

    def collect(self) -> GitData:
        now = time.time()
        repos = [
            RepoInfo("deskwatch", "~/code/deskwatch", "feature/ports", ahead=2, changed=3, untracked=1,
                     last_commit=now - 1500, subject="Add the servers panel"),
            RepoInfo("website", "~/code/website", "main", behind=4, last_commit=now - 6 * 3600,
                     subject="Update pricing page copy"),
            RepoInfo("notes", "~/code/notes", "main", untracked=2, last_commit=now - 2 * 86400,
                     subject="Weekly review"),
            RepoInfo("api-gateway", "~/work/api-gateway", "fix/timeouts", ahead=1, conflicts=1, changed=2,
                     last_commit=now - 3 * 86400, subject="Retry upstream calls once"),
            RepoInfo("dotfiles", "~/dotfiles", "main", last_commit=now - 19 * 86400, subject="Tidy shell aliases"),
        ]
        return GitData(repos, "~/code, ~/work")


class DemoServersPanel(ServersPanel):
    """Servers panel with made-up listeners: nothing is read from this machine."""

    def collect(self) -> ServersData:
        return ServersData([
            Listener(22, "0.0.0.0", "sshd"),
            Listener(3000, "127.0.0.1", "node"),
            Listener(5432, "127.0.0.1", "postgres"),
            Listener(6379, "127.0.0.1", "redis-server"),
            Listener(8080, "0.0.0.0", "python3", 4242),
        ], usage={4242: ProcInfo(4242, "python3", 3.0, 96 * 2**20)})


class DemoProcessesPanel(ProcessesPanel):
    """Processes panel with a made-up process list."""

    def __init__(self) -> None:
        pass

    def collect(self):
        t = time.time()
        mib = 2**20
        return pick_top([
            ProcInfo(101, "node", _wave(t, 11, 8, 42), 420 * mib),
            ProcInfo(102, "postgres", _wave(t, 17, 2, 14, 1.0), 310 * mib),
            ProcInfo(103, "claude", _wave(t, 9, 4, 28, 2.0), 260 * mib),
            ProcInfo(104, "Google Chrome", _wave(t, 13, 3, 20, 3.0), 1900 * mib),
            ProcInfo(105, "python3", _wave(t, 7, 0, 9, 4.0), 96 * mib),
            ProcInfo(106, "redis-server", 0.4, 12 * mib),
            ProcInfo(107, "kernel_task", 1.2, 640 * mib),
        ] + [ProcInfo(200 + i, "idle", 0.0, mib) for i in range(305)])


class DemoTodayPanel(TodayPanel):
    """Today panel with made-up totals."""

    def __init__(self) -> None:
        pass

    def collect(self) -> TodayData:
        return TodayData(7, 2, 1_340_000, [("Claude Code", 980_000), ("Codex CLI", 360_000)],
                         [("deskwatch", 5), ("website", 2)])


class DemoGitHubPanel(GitHubPanel):
    """GitHub panel with made-up PRs: the network is never used in demo mode."""

    def collect(self) -> GitHubData:
        return GitHubData(
            "ok", "you", [
                PullRequest("you/deskwatch", 44, "Add a processes panel", ci="pending"),
                PullRequest("you/deskwatch", 43, "Warn when an AI limit is close", ci="success"),
                PullRequest("you/website", 12, "Fix the pricing page on mobile", ci="failure"),
            ], 3,
            [PullRequest("team/api-gateway", 87, "Retry upstream calls once", author="sam")], 1,
            checked_at=time.time(),
        )


DEMO_PANELS: dict[str, type[Panel]] = {
    "system": DemoSystemPanel,
    "agents": DemoAgentsPanel,
    "git": DemoGitPanel,
    "servers": DemoServersPanel,
    "processes": DemoProcessesPanel,
    "today": DemoTodayPanel,
    "github": DemoGitHubPanel,
}
