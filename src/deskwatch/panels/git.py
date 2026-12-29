"""Git repos panel: branch, changes, ahead/behind and last commit.

Read-only. It runs `git status` and `git log` on repos it finds on this
machine and never fetches, pulls, commits or touches the network. Git is
started with a clean environment and with the settings that could run
programs from a repo's own config switched off.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import age, t
from deskwatch.panel import Panel, sanitize

# Folders (inside the home folder) where code usually lives. The current
# folder is always looked at too. DESKWATCH_REPOS replaces all of this.
COMMON_ROOTS = ("code", "projects", "dev", "src", "Developer", "work", "repos", "git", "workspace")
MAX_REPOS = 20
SCAN_EVERY = 60.0  # seconds between looks for new repos
GIT_TIMEOUT = 4.0
READ_BUDGET = 3.0  # seconds one refresh may spend reading repos; the rest waits for the next refresh

# Folders that macOS (and some other systems) guard with a privacy prompt, plus
# folders that never hold code. They are never opened while looking for repos,
# so deskwatch cannot be the reason a "would like to access your files" prompt
# appears. Name one of them yourself with --git-path if a repo really lives there.
SKIP_NAMES = frozenset({
    "Documents", "Desktop", "Downloads", "Library", "Pictures", "Movies", "Music", "Public",
    "Applications", "Mobile Documents", "OneDrive", "Dropbox", "node_modules", "venv", ".venv",
})
CONFIG_MAX_LINES = 50


@dataclass
class RepoInfo:
    name: str
    path: str
    branch: str = ""
    detached: bool = False
    ahead: int = 0
    behind: int = 0
    changed: int = 0
    untracked: int = 0
    conflicts: int = 0
    last_commit: float | None = None
    subject: str = ""
    error: str | None = None

    @property
    def dirty(self) -> bool:
        return bool(self.changed or self.untracked or self.conflicts)


@dataclass
class GitData:
    repos: list[RepoInfo]
    where: str
    git_missing: bool = False


def find_repos(roots: list[Path]) -> list[Path]:
    """Repos at, or one or two levels below, the given folders. Symlinks are not followed."""
    found: list[Path] = []
    seen: set[Path] = set()

    def is_repo(p: Path) -> bool:
        return not p.is_symlink() and (p / ".git").exists()

    def children(p: Path) -> list[Path]:
        try:
            names = sorted(c for c in p.iterdir() if c.name not in SKIP_NAMES and not c.name.startswith("."))
            return [c for c in names if not c.is_symlink() and c.is_dir()]
        except OSError:
            return []

    for root in roots:
        if not root.is_dir() or root.is_symlink():
            continue
        if is_repo(root):
            candidates = [root]
        else:
            candidates = []
            for child in children(root):
                if is_repo(child):
                    candidates.append(child)
                else:
                    candidates.extend(g for g in children(child) if is_repo(g))
        for c in candidates:
            real = c.resolve()
            if real not in seen:
                seen.add(real)
                found.append(c)
            if len(found) >= MAX_REPOS:
                return found
    return found


def config_file(env: dict[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "deskwatch" / "repos"


def _paths_from(text: str) -> list[Path]:
    """Folders from a plain text list: one per line, `#` starts a comment."""
    out = []
    for line in text.splitlines()[:CONFIG_MAX_LINES]:
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(Path(line).expanduser())
    return out


MAX_CONFIG_BYTES = 8192


def _read_head(path: Path, limit: int) -> str:
    """The first `limit` bytes of a regular file (a symlink to one is fine, dotfiles
    often are). Only that much is read, and a pipe can never make it wait."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        return os.read(fd, limit).decode("utf-8", errors="replace")
    finally:
        os.close(fd)


def default_roots(env: dict[str, str] | None = None) -> list[Path]:
    """Where to look for repos, most specific choice first:

    1. `DESKWATCH_REPOS` (what `--git-path` sets), folders separated like PATH
    2. the file ~/.config/deskwatch/repos, one folder per line
    3. the current folder and the common code folders in the home folder
    """
    env = os.environ if env is None else env
    custom = env.get("DESKWATCH_REPOS")
    if custom:
        return [Path(p).expanduser() for p in custom.split(os.pathsep) if p.strip()]
    try:
        listed = _paths_from(_read_head(config_file(env), MAX_CONFIG_BYTES))
    except OSError:
        listed = []
    if listed:
        return listed
    home = Path.home()
    return [Path.cwd()] + [home / name for name in COMMON_ROOTS]


_SAFE_FLAGS = (
    "-c", "core.fsmonitor=false",  # no file system monitor program
    "-c", "core.hooksPath=/dev/null",  # no hooks
    "-c", "protocol.allow=never",  # no network, even for a partial clone that misses objects
    "-c", "core.attributesFile=/dev/null",
)
_FILTER_KEY = re.compile(r"^filter\.(.+)\.(?:clean|smudge|process)$")


def _env() -> dict:
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "LC_ALL": "C",
        "GIT_OPTIONAL_LOCKS": "0",  # never write to the repo, not even the index
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_NO_LAZY_FETCH": "1",  # git 2.44+: never fetch missing objects
    }


def _run(path: Path, args: list, timeout: float = GIT_TIMEOUT) -> str:
    cmd = ["git", *_SAFE_FLAGS, "-C", str(path), *args]
    out = subprocess.run(cmd, capture_output=True, text=True, env=_env(), timeout=timeout, stdin=subprocess.DEVNULL)
    if out.returncode != 0:
        raise RuntimeError((out.stderr.strip().splitlines() or ["git failed"])[0])
    return out.stdout


def _no_filters(path: Path, timeout: float = GIT_TIMEOUT) -> list:
    """`-c` flags that switch off every content filter the repo's config names.

    `git status` runs a filter's `clean` command when it compares a file, so a
    filter in a repo's config could make a read start a program. Reading the
    config itself starts nothing.
    """
    try:
        listed = _run(path, ["config", "--name-only", "--get-regexp", r"^filter\."], timeout)
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return []  # no filters (git exits 1 when nothing matches)
    names = sorted({m.group(1) for m in map(_FILTER_KEY.match, listed.splitlines()) if m})
    flags: list = []
    for name in names[:50]:
        for kind in ("clean", "smudge", "process"):
            flags += ["-c", f"filter.{name}.{kind}="]
    return flags


def _git(path: Path, *args: str, timeout: float = GIT_TIMEOUT) -> str:
    """Run a read-only git command with filters, hooks, monitors and network off."""
    return _run(path, [*_no_filters(path, timeout), *args], timeout)


def time_left(deadline: float) -> float:
    """A git timeout that keeps a refresh near its budget: what is left, at least half a second."""
    return max(0.5, min(GIT_TIMEOUT, deadline - time.monotonic()))


def parse_status(text: str, info: RepoInfo) -> None:
    """Fill branch, ahead/behind and change counts from `git status --porcelain=v2 --branch`."""
    for line in text.splitlines():
        if line.startswith("# branch.head "):
            head = line[len("# branch.head ") :]
            info.detached = head == "(detached)"
            info.branch = "detached" if info.detached else head
        elif line.startswith("# branch.ab "):
            parts = line.split()
            try:
                info.ahead, info.behind = int(parts[2].lstrip("+")), abs(int(parts[3]))
            except (IndexError, ValueError):
                pass
        elif line.startswith("? "):
            info.untracked += 1
        elif line.startswith("u "):
            info.conflicts += 1
        elif line[:2] in ("1 ", "2 "):
            info.changed += 1


def read_repo(path: Path, deadline: float | None = None) -> RepoInfo:
    info = RepoInfo(name=path.name, path=str(path))

    def left() -> float:
        return GIT_TIMEOUT if deadline is None else time_left(deadline)

    try:
        status = _git(path, "status", "--porcelain=v2", "--branch", "--no-renames", "--ignore-submodules=all", timeout=left())
        parse_status(status, info)
        log = _git(path, "log", "-1", "--format=%ct%x1f%s", timeout=left()).strip()
        if log:
            stamp, _, subject = log.partition("\x1f")
            info.last_commit, info.subject = float(stamp), subject
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        info.error = f"{type(exc).__name__}"
    return info


def ago(epoch: float, now: float) -> str:
    return age(now - epoch)


class GitPanel(Panel):
    id = "git"
    rank = 30
    title = "Git repos"
    refresh_interval = 10.0

    def __init__(self) -> None:
        self._roots = default_roots()
        self._paths: list[Path] = []
        self._scanned = 0.0
        self._seen: dict[Path, tuple[float, RepoInfo]] = {}  # path -> (when read, result)

    def collect(self) -> GitData:
        where = ", ".join(sanitize(str(r)) for r in self._roots[:3])
        if shutil.which("git") is None:
            return GitData([], where, git_missing=True)
        now = time.monotonic()
        if now - self._scanned > SCAN_EVERY or not self._paths:
            self._paths = find_repos(self._roots)
            self._scanned = now
        # Read the repos that have waited longest first and stop when the budget is
        # used up, so one slow repo never keeps the whole panel on "loading".
        deadline = time.monotonic() + READ_BUDGET
        for path in sorted(self._paths, key=lambda p: self._seen.get(p, (0.0, None))[0]):
            if time.monotonic() > deadline:
                break
            self._seen[path] = (time.monotonic(), read_repo(path, deadline))
        self._seen = {p: v for p, v in self._seen.items() if p in self._paths}
        repos = [info for _, info in self._seen.values()]
        repos.sort(key=lambda r: r.last_commit or 0, reverse=True)
        return GitData(repos, where)

    def summary(self, data: GitData) -> str:
        if data.git_missing:
            return t("git.no_git")
        dirty = sum(1 for r in data.repos if r.dirty)
        return t("git.summary", count=len(data.repos), dirty=dirty)

    def status(self, data: GitData) -> Text:
        out = Text(t("git.status_label") + " ", style=theme.MUTED)
        if data.git_missing or not data.repos:
            out.append(t("git.no_git") if data.git_missing else t("git.none_short"), style=theme.MUTED)
            return out
        dirty = sum(1 for r in data.repos if r.dirty)
        out.append(f"{len(data.repos)} ", style=theme.TEXT)
        out.append(t("git.repos", count=len(data.repos)), style=theme.MUTED)
        out.append("  ")
        out.append(f"{dirty} " + t("git.dirty"), style=theme.WARN if dirty else theme.GOOD)
        return out

    def render(self, data: GitData, width: int, height: int) -> RenderableType:
        if data.git_missing:
            return Text(t("git.no_git"), style=theme.MUTED)
        if not data.repos:
            return Text(t("git.none", where=data.where), style=theme.MUTED)
        now = time.time()
        room = max(1, height - 2)  # leave a row for the footer
        shown = data.repos[:room] if len(data.repos) > room else data.repos
        name_w = min(22, max(len(r.name) for r in shown))
        branch_w = min(18, max(len(r.branch) for r in shown))
        name_w, branch_w = _fit_columns(shown, name_w, branch_w, width, now)
        rows = [_row(r, name_w, branch_w, width, now) for r in shown]
        if len(shown) < len(data.repos):
            rows.append(Text(t("git.more", count=len(data.repos) - len(shown)), style=theme.MUTED))
        elif height - len(rows) >= 3:
            rows.append(Text(""))
            rows.append(Text(t("git.footer", where=data.where), style=theme.MUTED))
        for row in rows:
            row.no_wrap = True
            row.overflow = "ellipsis"
        return Group(*rows)


def _row(r: RepoInfo, name_w: int, branch_w: int, width: int, now: float) -> Text:
    row = Text()
    if r.error or r.conflicts:
        row.append("● ", style=theme.BAD)
    elif r.dirty:
        row.append("● ", style=theme.WARN)
    else:
        row.append("● ", style=theme.GOOD)
    row.append(_pad(sanitize(r.name), name_w), style=theme.TEXT)
    row.append("  ")
    row.append(_pad(sanitize(r.branch), branch_w), style=theme.ACCENT)
    row.append("  ")
    if r.error:
        row.append(r.error, style=theme.BAD)
        return row
    ahead_behind = (f"↑{r.ahead}" if r.ahead else "  ") + " " + (f"↓{r.behind}" if r.behind else "  ")
    row.append(_pad(ahead_behind, 7), style=theme.MUTED)
    row.append_text(_bits(r))
    used = cell_len(row.plain)
    tail = ago(r.last_commit, now) if r.last_commit else ""
    if width - used > 30 and r.subject:
        row.append("  " + tail + "  ", style=theme.MUTED)
        room = width - cell_len(row.plain)
        row.append(set_cell_size(sanitize(r.subject), min(room, cell_len(sanitize(r.subject)))).rstrip(), style=theme.MUTED)
    elif tail:
        row.append("  " + tail, style=theme.MUTED)
    return row


def _bits(r: RepoInfo) -> Text:
    """The changes part of a row: conflicts, changed and new files, or clean."""
    bits = Text()
    if r.conflicts:
        bits.append(t("git.conflicts", n=r.conflicts) + " ", style=theme.BAD)
    if r.changed:
        bits.append(t("git.changed", n=r.changed) + " ", style=theme.WARN)
    if r.untracked:
        bits.append(t("git.new", n=r.untracked) + " ", style=theme.MUTED)
    if not r.dirty:
        bits.append(t("git.clean"), style=theme.MUTED)
    bits.rstrip()
    return bits


def _fit_columns(repos: list[RepoInfo], name_w: int, branch_w: int, width: int, now: float) -> tuple[int, int]:
    """Narrow the branch column, then the name column, so that the changes and
    the age of every row fit. Long names and branches end with an ellipsis."""
    need = 0
    for r in repos:
        if r.error:
            continue
        tail = ago(r.last_commit, now) if r.last_commit else ""
        # dot + 3 gaps + ahead/behind + changes + gap + age
        need = max(need, 2 + 2 + 2 + 7 + cell_len(_bits(r).plain) + (2 + cell_len(tail) if tail else 0))
    over = need + name_w + branch_w - width
    if over > 0:
        cut = min(over, max(0, branch_w - 5))
        branch_w, over = branch_w - cut, over - cut
    if over > 0:
        name_w -= min(over, max(0, name_w - 6))
    return name_w, branch_w


def _pad(text: str, width: int) -> str:
    """Fit text to a column, ending a cut text with an ellipsis."""
    if cell_len(text) > width:
        return set_cell_size(text, width - 1) + "…" if width > 1 else set_cell_size(text, width)
    return set_cell_size(text, width) if cell_len(text) != width else text
