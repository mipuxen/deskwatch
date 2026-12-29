"""Servers panel: the TCP ports this machine is listening on, and who owns them.

Local and read-only. It looks at the operating system's own list of
listening sockets (`/proc` on Linux, psutil or `lsof` elsewhere) and never
connects to anything. A port that listens on every network interface is
marked "exposed": it is open to the network, though a firewall may still block it.
"""

from __future__ import annotations

import ipaddress
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import t
from deskwatch.panel import Panel, sanitize
from deskwatch.panels._procs import ProcInfo, ProcSampler, short_bytes

MAX_LISTENERS = 60  # rows whose owner gets a CPU and memory sample; every port is still counted
LISTEN_STATE = "0A"  # TCP_LISTEN in /proc/net/tcp
COMMAND_TIMEOUT = 4.0


@dataclass(frozen=True)
class Listener:
    port: int
    address: str
    process: str = ""
    pid: int | None = None

    @property
    def exposed(self) -> bool:
        """True when the socket accepts connections from other machines."""
        try:
            ip = ipaddress.ip_address(self.address.strip("[]"))
        except ValueError:
            return self.address in ("*", "")
        return not (ip.is_loopback or (getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback))


@dataclass
class ServersData:
    listeners: list[Listener]
    note: str = ""  # why the list may be incomplete
    usage: dict[int, ProcInfo] = field(default_factory=dict)  # pid -> CPU and memory of the owner


def _hex_ip(hexa: str) -> str:
    """An address from /proc/net/tcp: little-endian 32-bit words in hex."""
    raw = bytes.fromhex(hexa)
    swapped = b"".join(raw[i : i + 4][::-1] for i in range(0, len(raw), 4))
    return str(ipaddress.ip_address(swapped))


def parse_proc_net(text: str) -> list[tuple[str, int, int]]:
    """(address, port, socket inode) of every listening socket in /proc/net/tcp[6]."""
    out = []
    for line in text.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 10 or cols[3] != LISTEN_STATE:
            continue
        try:
            addr_hex, port_hex = cols[1].split(":")
            out.append((_hex_ip(addr_hex), int(port_hex, 16), int(cols[9])))
        except (ValueError, IndexError):
            continue
    return out


def parse_lsof(text: str) -> list[Listener]:
    """Listeners from `lsof -F pcn` output: p<pid>, c<command>, n<address:port> lines."""
    out: list[Listener] = []
    pid: int | None = None
    command = ""
    for line in text.splitlines():
        if not line:
            continue
        tag, value = line[0], line[1:]
        if tag == "p":
            pid = int(value) if value.isdigit() else None
            command = ""
        elif tag == "c":
            command = value
        elif tag == "n":
            host, _, port = value.rpartition(":")
            if port.isdigit():
                out.append(Listener(int(port), host.strip("[]") or "*", command, pid))
    return out


def _inode_owners() -> dict[int, tuple[int, str]]:
    """Map socket inode -> (pid, process name) for the processes we may look into."""
    owners: dict[int, tuple[int, str]] = {}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            fds = list((proc / "fd").iterdir())
            name = (proc / "comm").read_text().strip()
        except OSError:  # a process of another user, or one that just ended
            continue
        for fd in fds:
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            m = re.fullmatch(r"socket:\[(\d+)\]", target)
            if m:
                owners.setdefault(int(m.group(1)), (int(proc.name), name))
    return owners


def _linux() -> ServersData:
    found: list[tuple[str, int, int]] = []
    for name in ("tcp", "tcp6"):
        try:
            found += parse_proc_net(Path(f"/proc/net/{name}").read_text())
        except OSError:
            pass
    owners = _inode_owners() if found else {}
    listeners = []
    hidden = 0
    for addr, port, inode in found:
        pid, proc = owners.get(inode, (None, ""))
        hidden += pid is None
        listeners.append(Listener(port, addr, proc, pid))
    return ServersData(_tidy(listeners), "owner_hidden" if hidden else "")


def _psutil() -> ServersData | None:
    try:
        import psutil  # type: ignore[import-not-found]

        listeners = []
        for c in psutil.net_connections(kind="tcp"):
            if c.status != psutil.CONN_LISTEN or not c.laddr:
                continue
            name = ""
            if c.pid:
                try:
                    name = psutil.Process(c.pid).name()
                except psutil.Error:
                    pass
            listeners.append(Listener(c.laddr.port, c.laddr.ip, name, c.pid))
        return ServersData(_tidy(listeners))
    except Exception:  # noqa: BLE001 - AccessDenied on macOS, or psutil missing
        return None


def _lsof() -> ServersData | None:
    if shutil.which("lsof") is None:
        return None
    try:
        out = subprocess.run(
            ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-F", "pcn"],
            capture_output=True, text=True, timeout=COMMAND_TIMEOUT, stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    # lsof exits 1 when it finds nothing; that is a valid, empty answer.
    return ServersData(_tidy(parse_lsof(out.stdout)), "owner_hidden")


def _tidy(listeners: list[Listener]) -> list[Listener]:
    """One row per port and process: a service on both IPv4 and IPv6 is shown once.
    If any of its sockets is open to the network the row is marked exposed."""
    best: dict[tuple[int, str, int | None], Listener] = {}
    for item in listeners:
        key = (item.port, item.process, item.pid)
        old = best.get(key)
        if old is None or (item.exposed and not old.exposed):
            best[key] = item
    return sorted(best.values(), key=lambda x: (x.port, x.process))


def read_listeners() -> ServersData:
    if sys.platform.startswith("linux"):
        return _linux()
    return _psutil() or _lsof() or ServersData([], "unavailable")


class ServersPanel(Panel):
    id = "servers"
    title = "Servers"
    rank = 40
    refresh_interval = 5.0
    needs_two_samples = True

    def __init__(self) -> None:
        self._sampler = ProcSampler()

    def collect(self) -> ServersData:
        data = read_listeners()
        pids = {x.pid for x in data.listeners[:MAX_LISTENERS] if x.pid}
        data.usage = {p.pid: p for p in self._sampler.sample(pids)}
        return data

    def summary(self, data: ServersData) -> str:
        exposed = sum(1 for x in data.listeners if x.exposed)
        return t("servers.summary", count=len(data.listeners), exposed=exposed)

    def status(self, data: ServersData) -> Text:
        out = Text(t("servers.status_label") + " ", style=theme.MUTED)
        if data.note == "unavailable":
            out.append(t("servers.unavailable"), style=theme.MUTED)
            return out
        exposed = sum(1 for x in data.listeners if x.exposed)
        out.append(f"{len(data.listeners)} ", style=theme.TEXT)
        out.append(t("servers.open"), style=theme.MUTED)
        if exposed:
            out.append(f"  {exposed} " + t("servers.exposed"), style=theme.WARN)
        return out

    def render(self, data: ServersData, width: int, height: int) -> RenderableType:
        if data.note == "unavailable":
            return Text(t("servers.unavailable"), style=theme.MUTED)
        if not data.listeners:
            return Text(t("servers.none"), style=theme.MUTED)
        room = max(1, height - 2)
        shown = data.listeners if len(data.listeners) <= room else data.listeners[: room - 1]
        # The label column is as wide as the longest translated label, plus a gap.
        labels = (t("servers.exposed_label"), t("servers.local_label"))
        label_w = max(cell_len(x) for x in labels) + 2
        # CPU and memory of the owner go on the right when there is room for them.
        name_w = max(4, min(22, width - 9 - label_w - 14))
        rows = []
        for item in shown:
            row = Text()
            row.append("● ", style=theme.WARN if item.exposed else theme.GOOD)
            row.append(f"{item.port:>5}  ", style=theme.TEXT)
            label = t("servers.exposed_label") if item.exposed else t("servers.local_label")
            row.append(set_cell_size(label, label_w), style=theme.WARN if item.exposed else theme.MUTED)
            name = sanitize(item.process) or t("servers.unknown_owner")
            use = data.usage.get(item.pid) if item.pid else None
            if use is not None and width >= 44:
                row.append(set_cell_size(name, name_w), style=theme.ACCENT)
                row.append(f"{use.cpu:>5.0f}%", style=theme.usage_color(min(100.0, use.cpu)))
                row.append(f" {short_bytes(use.rss):>6}", style=theme.MUTED)
            else:
                row.append(name, style=theme.ACCENT if item.process else theme.MUTED)
            rows.append(row)
        if len(shown) < len(data.listeners):
            rows.append(Text(t("servers.more", count=len(data.listeners) - len(shown)), style=theme.MUTED))
        elif height - len(rows) >= 3:
            rows.append(Text(""))
            note = t("servers.footer_hidden") if data.note == "owner_hidden" else t("servers.footer")
            rows.append(Text(note, style=theme.MUTED))
        for row in rows:
            row.no_wrap = True
            row.overflow = "ellipsis"
        return Group(*rows)
