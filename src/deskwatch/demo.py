"""Demo mode: made-up data, so deskwatch can be tried (or screenshotted)
without any agent logs. Nothing is read from the machine in this mode.
"""

from __future__ import annotations

import math
import time

from deskwatch.panel import Panel
from deskwatch.panels._agent_sources import AgentUsage, Limit
from deskwatch.panels.agents import AgentsPanel
from deskwatch.panels.system import HISTORY, SystemPanel, SystemStats


def _wave(t: float, period: float, low: float, high: float, phase: float = 0.0) -> float:
    return low + (high - low) * (0.5 + 0.5 * math.sin(2 * math.pi * t / period + phase))


class DemoSystemPanel(SystemPanel):
    """System panel fed by smooth, repeating fake load."""

    def __init__(self) -> None:
        super().__init__()
        now = time.time()
        for i in range(HISTORY // 2, 0, -1):  # start with a filled history
            self._cpu_hist.append(self._cpu(now - i))
            self._mem_hist.append(self._mem(now - i))

    @staticmethod
    def _cpu(t: float) -> float:
        return min(98.0, _wave(t, 37, 12, 55) + _wave(t, 7, 0, 25, 1.3))

    @staticmethod
    def _mem(t: float) -> float:
        return _wave(t, 150, 44, 68) + _wave(t, 23, 0, 4)

    def collect(self) -> SystemStats:
        t = time.time()
        cpu, mem = self._cpu(t), self._mem(t)
        self._cpu_hist.append(cpu)
        self._mem_hist.append(mem)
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
            cpu_history=list(self._cpu_hist),
            mem_history=list(self._mem_hist),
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
                       limits=[Limit("5h", 38.0, now + 3 * 3600 + 600), Limit("7d", 12.0, now + 4 * 86400)]),
            AgentUsage("gemini", "Gemini CLI", True, sum(gemini_h[-5:]), sum(gemini_h), sum(days(300_000, 4.0)),
                       now - 7200, hourly=gemini_h, daily=days(300_000, 4.0),
                       limits_note="agents.plan_limit", files=3),
        ]


DEMO_PANELS: dict[str, type[Panel]] = {"system": DemoSystemPanel, "agents": DemoAgentsPanel}
