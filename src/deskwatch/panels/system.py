"""System stats panel: CPU, memory, disk, load, uptime.

Read-only. Uses `psutil` when it is installed; otherwise falls back to
the standard library and Linux `/proc`, so Linux needs no extra package.
"""

from __future__ import annotations

import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import t
from deskwatch.charts import sparkline
from deskwatch.panel import Panel

try:  # optional dependency
    import psutil  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - depends on the environment
    psutil = None


@dataclass
class SystemStats:
    """One reading. `None` means "not available on this system".
    """

    cpu_percent: float | None = None
    mem_total: int | None = None
    mem_used: int | None = None
    disk_total: int | None = None
    disk_used: int | None = None
    load: tuple[float, float, float] | None = None
    uptime: float | None = None
    cores: list[float] = field(default_factory=list)


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text()
    except OSError:
        return None


def parse_cpu_times(text: str) -> tuple[int, int] | None:
    """Parse the first line of /proc/stat into (idle, total) jiffies.
    """
    try:
        first = text.splitlines()[0].split()
        if first[0] != "cpu":
            return None
        nums = [int(x) for x in first[1:]]
        idle = nums[3] + (nums[4] if len(nums) > 4 else 0)  # idle + iowait
        return idle, sum(nums[:8])
    except (IndexError, ValueError):
        return None


def parse_meminfo(text: str) -> tuple[int, int] | None:
    """Parse /proc/meminfo into (total, used) bytes.
    """
    values: dict[str, int] = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            values[key] = int(parts[0]) * 1024
    total, avail = values.get("MemTotal"), values.get("MemAvailable")
    if total is None or avail is None:
        return None
    return total, total - avail



class SystemPanel(Panel):
    id = "system"
    rank = 10
    title = "System"
    refresh_interval = 1.0

    def __init__(self) -> None:
        # Previous /proc/stat reading, needed to compute CPU % over time.
        self._prev_cpu: tuple[int, int] | None = None
        self._prev_cores: list[tuple[int, int]] = []

    def collect(self) -> SystemStats:
        s = SystemStats()
        if psutil is not None:
            s.cpu_percent = psutil.cpu_percent(interval=None)
            s.cores = list(psutil.cpu_percent(interval=None, percpu=True))
            vm = psutil.virtual_memory()
            s.mem_total, s.mem_used = vm.total, vm.total - vm.available
            s.uptime = time.time() - psutil.boot_time()
        else:
            s.cpu_percent = self._proc_cpu()
            s.cores = self._proc_cores()
            mem = parse_meminfo(_read("/proc/meminfo") or "")
            if mem:
                s.mem_total, s.mem_used = mem
            up = _read("/proc/uptime")
            if up:
                try:
                    s.uptime = float(up.split()[0])
                except (IndexError, ValueError):
                    pass
        try:
            du = shutil.disk_usage(Path.home().anchor or "/")
            s.disk_total, s.disk_used = du.total, du.used
        except OSError:
            pass
        try:
            s.load = os.getloadavg()
        except (OSError, AttributeError):
            pass
        return s

    def _proc_cores(self) -> list[float]:
        """Per-core CPU % from /proc/stat (Linux only)."""
        text = _read("/proc/stat") or ""
        cur: list[tuple[int, int]] = []
        for line in text.splitlines():
            head = line.split(" ", 1)[0]
            if head.startswith("cpu") and head != "cpu":
                t = parse_cpu_times(line.replace(head, "cpu", 1))
                if t:
                    cur.append(t)
        prev, self._prev_cores = self._prev_cores, cur
        if len(prev) != len(cur):
            return []
        out = []
        for (pi, pt), (ci, ct) in zip(prev, cur):
            d = ct - pt
            out.append(100.0 * (1 - (ci - pi) / d) if d > 0 else 0.0)
        return out

    def _proc_cpu(self) -> float | None:
        cur = parse_cpu_times(_read("/proc/stat") or "")
        prev, self._prev_cpu = self._prev_cpu, cur
        if cur is None or prev is None:
            return None
        d_total = cur[1] - prev[1]
        if d_total <= 0:
            return None
        return 100.0 * (1 - (cur[0] - prev[0]) / d_total)

    def status(self, data: SystemStats) -> Text:
        out = Text()
        for label, pct in (
            ("CPU", data.cpu_percent),
            ("MEM", 100 * data.mem_used / data.mem_total if data.mem_total else None),
            ("DISK", 100 * data.disk_used / data.disk_total if data.disk_total else None),
        ):
            if pct is None:
                continue
            if out:
                out.append("  ")
            out.append(f"{label} ", style=theme.MUTED)
            out.append(f"{pct:.0f}%", style=theme.usage_color(pct))
        return out if out else Text(t("common.no_data"), style=theme.MUTED)

    def summary(self, data: SystemStats) -> str:
        bits = []
        if data.cpu_percent is not None:
            bits.append(f"CPU {data.cpu_percent:.0f}%")
        if data.mem_total:
            bits.append(f"MEM {100 * data.mem_used / data.mem_total:.0f}%")
        return "  ".join(bits) or t("common.no_data")

    def render(self, data: SystemStats, width: int, height: int) -> RenderableType:
        rows: list[Text] = []
        bar_w = max(8, min(60, width - 30))
        if data.cpu_percent is not None:
            rows.append(_bar("CPU ", data.cpu_percent, f"{data.cpu_percent:5.1f}%", bar_w))
        else:
            rows.append(Text(t("system.measuring"), style=theme.MUTED))
        if data.mem_total:
            pct = 100 * data.mem_used / data.mem_total
            rows.append(_bar("MEM ", pct, f"{_gib(data.mem_used)}/{_gib(data.mem_total)}", bar_w))
        if data.disk_total:
            pct = 100 * data.disk_used / data.disk_total
            rows.append(_bar("DISK", pct, f"{_gib(data.disk_used)}/{_gib(data.disk_total)}", bar_w))
        info = []
        if data.load:
            info.append(t("system.load") + " " + " ".join(f"{x:.2f}" for x in data.load))
        if data.uptime is not None:
            info.append(t("system.up") + " " + _duration(data.uptime))
        if info:
            rows.append(Text("  ".join(info), style=theme.MUTED))
        spare = height - len(rows)
        if data.cores and spare >= 2:
            core_rows = _core_rows(data.cores, width, max_rows=8)
            if len(core_rows) + 1 > spare:  # not enough room (a blank row comes first): one strip instead
                core_rows = _core_rows(data.cores, width, max_rows=0)
            rows.append(Text(""))
            rows.extend(core_rows)
        return Group(*_no_wrap(rows))


def _core_rows(cores: list[float], width: int, max_rows: int) -> list[Text]:
    """Per-core bars laid out in as many columns as fit."""
    cell = 26
    cols = max(1, min(len(cores), width // cell))
    per_col = -(-len(cores) // cols)  # ceil
    if per_col > max_rows:  # too many cores for the space: fall back to one strip
        line = Text(t("system.cores") + " ", style=theme.MUTED)
        line.append_text(sparkline(cores, max(1, min(len(cores), width - cell_len(line.plain) - 1))))
        return [line]
    bar_w = max(6, cell - 14)
    rows = []
    for r in range(per_col):
        row = Text()
        for c in range(cols):
            i = c * per_col + r
            if i >= len(cores):
                continue
            row.append(f"{i:<2} ", style=theme.MUTED)
            row.append_text(_bar("", cores[i], f"{cores[i]:3.0f}%", bar_w))
            row.append("   ")
        rows.append(row)
    return rows


def _gib(n: float) -> str:
    return f"{n / 2**30:.1f}G"


def _duration(seconds: float) -> str:
    seconds = int(seconds)
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h}h" if d else f"{h}h {m}m"


def _bar(label: str, pct: float, text: str, width: int) -> Text:
    """A coloured usage bar. Green below 60%, yellow below 85%, else red.
    """
    pct = max(0.0, min(100.0, pct))
    filled = round(width * pct / 100)
    color = theme.usage_color(pct)
    t = Text(f"{label} ")
    t.append("█" * filled, style=color)
    t.append("░" * (width - filled), style=theme.FAINT)
    t.append(f" {text}")
    return t


def _no_wrap(rows: list[Text]) -> list[Text]:
    """Cut long rows with an ellipsis instead of wrapping them onto more lines."""
    for row in rows:
        row.no_wrap = True
        row.overflow = "ellipsis"
    return rows
