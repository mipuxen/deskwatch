"""Per-process CPU and memory readings, shared by the processes and servers panels.

Read-only: it only looks at what the operating system already shows (psutil
when it is installed, `/proc` on Linux, `ps` elsewhere). It never signals,
stops or changes a process. Processes of other users that the system hides
are simply left out.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

PS_TIMEOUT = 4.0
MAX_PROCS = 5000  # safety cap per reading


@dataclass(frozen=True)
class ProcInfo:
    pid: int
    name: str
    cpu: float  # percent of one core, can be above 100 on several cores
    rss: int  # resident memory in bytes


def _page_size() -> int:
    try:
        return os.sysconf("SC_PAGE_SIZE")
    except (ValueError, OSError, AttributeError):
        return 4096


def _clock_ticks() -> int:
    try:
        return os.sysconf("SC_CLK_TCK")
    except (ValueError, OSError, AttributeError):
        return 100


def parse_proc_stat(text: str) -> tuple[str, int, int, int] | None:
    """(name, CPU ticks used, resident pages, start time) from a /proc/<pid>/stat line.

    The name sits in parentheses and may itself contain spaces or ")".
    """
    left, right = text.find("("), text.rfind(")")
    if left < 0 or right < left:
        return None
    rest = text[right + 2 :].split()
    try:
        # rest[0] is field 3 (state): utime is field 14, stime 15, starttime 22, rss 24.
        return text[left + 1 : right], int(rest[11]) + int(rest[12]), int(rest[21]), int(rest[19])
    except (IndexError, ValueError):
        return None


def parse_ps(text: str) -> list[ProcInfo]:
    """Rows of `ps -Ao pid=,pcpu=,rss=,comm=` (rss in KiB)."""
    out = []
    for line in text.splitlines():
        cols = line.split(None, 3)
        if len(cols) < 4:
            continue
        try:
            pid, cpu, rss = int(cols[0]), float(cols[1].replace(",", ".")), int(cols[2]) * 1024
        except ValueError:
            continue
        out.append(ProcInfo(pid, os.path.basename(cols[3].strip()) or cols[3].strip(), cpu, rss))
    return out


class ProcSampler:
    """Takes readings; CPU percent is measured between two readings.

    Each panel keeps its own sampler, so panels never share state across threads.
    """

    def __init__(self) -> None:
        # (pid, start time) -> CPU ticks (Linux /proc). The start time tells a new
        # process from an old one that had the same pid.
        self._prev: dict[tuple[int, int], int] = {}
        self._prev_at = 0.0
        self._psutil_procs: dict[int, object] = {}

    def sample(self, pids: Iterable[int] | None = None) -> list[ProcInfo]:
        """Readings for `pids`, or for every visible process when None."""
        wanted = None if pids is None else set(pids)
        if wanted is not None and not wanted:
            return []
        out = self._psutil(wanted)
        if out is None:
            out = self._proc(wanted) if sys.platform.startswith("linux") else self._ps(wanted)
        return out

    def _psutil(self, wanted: set[int] | None) -> list[ProcInfo] | None:
        try:
            import psutil  # type: ignore[import-not-found]
        except ImportError:
            return None
        out = []
        alive = {}
        try:
            pids = list(wanted) if wanted is not None else psutil.pids()[:MAX_PROCS]
        except Exception:  # noqa: BLE001
            return None
        for pid in pids:
            # Keep the Process objects: psutil measures CPU since the last call on the same object.
            proc = self._psutil_procs.get(pid)
            try:
                if proc is not None and not proc.is_running():
                    proc = None  # the pid now belongs to a new process (is_running compares start times)
                if proc is None:
                    proc = psutil.Process(pid)
                with proc.oneshot():
                    info = ProcInfo(pid, proc.name(), proc.cpu_percent(None), proc.memory_info().rss)
            except Exception:  # noqa: BLE001 - ended, or of another user
                continue
            alive[pid] = proc
            out.append(info)
        self._psutil_procs = alive
        return out

    def _proc(self, wanted: set[int] | None) -> list[ProcInfo]:
        now = time.monotonic()
        elapsed = now - self._prev_at if self._prev_at else 0.0
        ticks_per_s = _clock_ticks()
        page = _page_size()
        if wanted is None:
            try:
                pids = [int(p.name) for p in Path("/proc").iterdir() if p.name.isdigit()][:MAX_PROCS]
            except OSError:
                pids = []
        else:
            pids = list(wanted)
        cur: dict[tuple[int, int], int] = {}
        out = []
        for pid in pids:
            try:
                parsed = parse_proc_stat(Path(f"/proc/{pid}/stat").read_text(errors="replace"))
            except OSError:
                continue
            if parsed is None:
                continue
            name, ticks, pages, start = parsed
            key = (pid, start)
            cur[key] = ticks
            cpu = 0.0
            if elapsed > 0 and key in self._prev:
                cpu = max(0.0, 100.0 * (ticks - self._prev[key]) / ticks_per_s / elapsed)
            out.append(ProcInfo(pid, name, cpu, pages * page))
        self._prev, self._prev_at = cur, now
        return out

    def _ps(self, wanted: set[int] | None) -> list[ProcInfo]:
        if shutil.which("ps") is None:
            return []
        cmd = ["ps", "-o", "pid=,pcpu=,rss=,comm="]
        cmd += ["-p", ",".join(str(p) for p in sorted(wanted))] if wanted is not None else ["-A"]
        try:
            out = subprocess.run(
                cmd, capture_output=True, text=True, timeout=PS_TIMEOUT, stdin=subprocess.DEVNULL,
                env={"PATH": os.environ.get("PATH", ""), "LC_ALL": "C"},
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        return parse_ps(out.stdout)[:MAX_PROCS]


def short_bytes(n: int) -> str:
    """Compact size: 820M, 1.4G."""
    if n >= 1 << 30:
        return f"{n / (1 << 30):.1f}G"
    if n >= 1 << 20:
        return f"{n // (1 << 20)}M"
    return f"{n // 1024}K"
