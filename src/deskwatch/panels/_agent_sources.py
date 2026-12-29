"""Readers for local AI agent logs (token usage and limits).

Everything here only READS files that the agents already wrote on this
machine. Nothing is sent anywhere. Files are read incrementally (only
the new bytes since the last cycle) so the dashboard stays smooth even
with many large logs. To support a new agent, add one `Source`.

Note: the Codex CLI and Gemini CLI readers follow their documented
log layouts but are best-effort; formats can change between versions.
Claude: the local logs do not contain plan limits, so only usage is shown.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import stat
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

HOUR = 3600
BUCKET = 60  # usage is kept per minute, so a "last 5 hours" total is off by a minute at most
FUTURE_SLACK = 300  # events stamped further ahead than this (a wrong clock) are not counted
WINDOW_DAYS = 7
MAX_FILES = 2000  # safety cap
MAX_READ = 8 * 1024 * 1024  # bytes per file per cycle / bir siklda fayldan
MAX_JSON_FILE = 20 * 1024 * 1024  # whole-file JSON logs larger than this are skipped
MAX_CYCLE_READ = 64 * 1024 * 1024  # bytes one agent may read per cycle; the rest waits for the next


@dataclass
class Limit:
    """A usage limit the agent itself reported."""

    label: str
    used_percent: float
    resets_at: float | None = None  # epoch seconds
    budget: bool = False  # True: a token budget the user set, not a limit the agent reported


@dataclass
class FileState:
    offset: int = 0
    inode: int | None = None
    buckets: dict[int, int] = field(default_factory=dict)  # minute epoch -> tokens
    seen: dict[str, tuple[float, int]] = field(default_factory=dict)  # message key -> (time, tokens counted)
    last_event: float = 0.0
    limits: list[Limit] = field(default_factory=list)
    limits_at: float = 0.0


def parse_ts(value: object) -> float | None:
    """ISO-8601 or epoch (s/ms) to epoch seconds."""
    try:
        if isinstance(value, (int, float)):
            v = float(value)
            return v / 1000 if v > 1e11 else v
        if isinstance(value, str):
            text = value.replace("Z", "+00:00")
            # Python 3.9 only accepts 3 or 6 fraction digits; keep 6 at most.
            text = re.sub(r"(\.\d{6})\d+", r"\1", text)
            text = re.sub(r"\.(\d{1,5})(?=[+-]|$)", lambda m: "." + m.group(1).ljust(6, "0"), text)
            dt = datetime.fromisoformat(text)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
    except (ValueError, OverflowError):
        pass
    return None


def _int(v: object) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


# --- line parsers: obj -> (timestamp, tokens, dedupe key | None) -------------------


def claude_event(obj: dict) -> tuple[float, int, str | None] | None:
    if obj.get("type") != "assistant":
        return None
    msg = obj.get("message")
    usage = msg.get("usage") if isinstance(msg, dict) else None
    ts = parse_ts(obj.get("timestamp"))
    if not isinstance(usage, dict) or ts is None:
        return None
    # cache reads are not counted: they are re-reads, not new usage.
    tokens = (
        _int(usage.get("input_tokens"))
        + _int(usage.get("output_tokens"))
        + _int(usage.get("cache_creation_input_tokens"))
    )
    key = f"{msg.get('id')}:{obj.get('requestId')}" if msg.get("id") else None
    return ts, tokens, key


def codex_event(obj: dict) -> tuple[float, int, str | None] | None:
    payload = obj.get("payload")
    if obj.get("type") != "event_msg" or not isinstance(payload, dict):
        return None
    if payload.get("type") != "token_count":
        return None
    info = payload.get("info")
    ts = parse_ts(obj.get("timestamp"))
    if not isinstance(info, dict) or ts is None:
        return None
    last = info.get("last_token_usage")
    if not isinstance(last, dict):
        return None
    tokens = _int(last.get("input_tokens")) + _int(last.get("output_tokens"))
    # Codex can write the same token_count event twice. The running total in the
    # event tells them apart: the same total means no new tokens.
    total = info.get("total_token_usage")
    key = None
    if isinstance(total, dict) and _int(total.get("total_tokens")):
        key = f"total:{_int(total.get('total_tokens'))}"
    return ts, tokens, key


def codex_limits(obj: dict, now: float) -> list[Limit] | None:
    payload = obj.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "token_count":
        return None
    rl = payload.get("rate_limits")
    if not isinstance(rl, dict):
        return None
    # A reset given as "in N seconds" counts from when the event was written,
    # not from when deskwatch reads it.
    written = parse_ts(obj.get("timestamp"))
    base = written if written is not None and math.isfinite(written) else now
    out = []
    for key, label in (("primary", "5h"), ("secondary", "weekly")):
        w = rl.get(key)
        if not isinstance(w, dict) or not isinstance(w.get("used_percent"), (int, float)):
            continue
        reset = None
        if isinstance(w.get("resets_in_seconds"), (int, float)):
            reset = base + float(w["resets_in_seconds"])
        elif isinstance(w.get("resets_at"), (int, float)):
            reset = float(w["resets_at"])
        if isinstance(w.get("window_minutes"), (int, float)):
            m = int(w["window_minutes"])
            label = f"{m // 60}h" if m < 2880 else f"{round(m / 1440)}d"
        out.append(Limit(label, float(w["used_percent"]), reset))
    return out or None


# --- sources -------------------------------------------------------------------------


@dataclass
class Source:
    """One agent. `roots` are searched for `suffix` files.
    """

    id: str
    name: str
    roots: Callable[[], list[Path]]
    suffix: str
    event: Callable[[dict], tuple[float, int, str | None] | None] | None = None
    limits: Callable[[dict, float], list[Limit] | None] | None = None
    whole_file_json: Callable[[dict], Iterator[tuple[float, int]]] | None = None
    limits_note: str = ""


def _env_path(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default).expanduser()


def gemini_events(doc: dict) -> Iterator[tuple[float, int]]:
    for m in doc.get("messages") or []:
        if not isinstance(m, dict) or m.get("type") != "gemini":
            continue
        t = m.get("tokens")
        ts = parse_ts(m.get("timestamp"))
        if isinstance(t, dict) and ts is not None:
            total = _int(t.get("total")) or _int(t.get("input")) + _int(t.get("output"))
            yield ts, total


SOURCES: list[Source] = [
    Source(
        "claude",
        "Claude Code",
        lambda: [_env_path("CLAUDE_CONFIG_DIR", ".claude") / "projects"],
        ".jsonl",
        event=claude_event,
        limits_note="agents.plan_limit",
    ),
    Source(
        "codex",
        "Codex CLI",
        lambda: [_env_path("CODEX_HOME", ".codex") / "sessions"],
        ".jsonl",
        event=codex_event,
        limits=codex_limits,
    ),
    Source(
        "gemini",
        "Gemini CLI",
        lambda: [Path.home() / ".gemini" / "tmp"],
        ".json",
        whole_file_json=gemini_events,
        limits_note="agents.plan_limit",
    ),
]


def find_files(roots: list[Path], suffix: str, since: float, limit: int = MAX_FILES) -> list[tuple[Path, os.stat_result]]:
    """Recently modified regular files, at most `limit`.

    Symlinks below the roots are not followed, and only regular files are
    kept: a named pipe or a device could block a read. (A root folder itself
    may be a symlink, for example a ~/.claude kept in a dotfiles repo.)
    """
    found: list[tuple[Path, os.stat_result]] = []
    stack = [r for r in roots if r.is_dir()]
    while stack and len(found) < limit:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if len(found) >= limit:
                        break
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.name.endswith(suffix):
                            st = e.stat(follow_symlinks=False)
                            if stat.S_ISREG(st.st_mode) and st.st_mtime >= since:
                                found.append((Path(e.path), st))
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def _open_regular(path: Path):
    """Open a file for reading only if it is still a regular file and not a symlink.

    The type is checked again on the open file, so a file swapped for a pipe
    after the scan can neither block nor be read.
    """
    # O_BINARY: on Windows a plain open turns \r\n into \n, and byte offsets would drift.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"not a regular file: {path.name}")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


@dataclass
class AgentUsage:
    id: str
    name: str
    detected: bool
    tokens_5h: int = 0
    tokens_24h: int = 0
    tokens_7d: int = 0
    last_event: float = 0.0
    limits: list[Limit] = field(default_factory=list)
    limits_note: str = ""
    hourly: list[int] = field(default_factory=list)  # last 24 hours, oldest first
    daily: list[int] = field(default_factory=list)  # last 7 days (24h slots back from now), oldest first
    files: int = 0  # recent log files that were scanned
    where: str = ""  # first log folder, shown as a hint when there is no usage
    tokens_today: int = 0  # since local midnight


class UsageReader:
    """Keeps per-file state between cycles; `read()` returns fresh totals.
    """

    def __init__(self, sources: list[Source] | None = None, days: int = WINDOW_DAYS) -> None:
        self.sources = sources if sources is not None else SOURCES
        self.days = max(1, min(WINDOW_DAYS, days))
        self._state: dict[Path, FileState] = {}
        self._budget = MAX_CYCLE_READ

    def read(self, now: float | None = None) -> list[AgentUsage]:
        now = time.time() if now is None else now
        since = min(now - self.days * 86400, local_midnight(now))
        midnight = local_midnight(now)
        out = []
        alive: set[Path] = set()
        for src in self.sources:
            roots = src.roots()
            files = find_files(roots, src.suffix, since)
            usage = AgentUsage(
                src.id,
                src.name,
                any(r.is_dir() for r in roots),
                limits_note=src.limits_note,
                files=len(files),
                where=_tilde(roots[0]) if roots else "",
            )
            best_limit_at = 0.0
            self._budget = MAX_CYCLE_READ
            hourly = [0] * 24
            daily = [0] * WINDOW_DAYS
            for path, st in files:
                alive.add(path)
                fs = self._state.setdefault(path, FileState())
                try:
                    if self._budget > 0:
                        self._update(src, path, st, fs, now)
                except OSError:
                    continue
                _prune(fs, now - WINDOW_DAYS * 86400 - BUCKET)
                for minute, tok in fs.buckets.items():
                    age = now - minute
                    if age < 0:  # a little ahead of this clock (within FUTURE_SLACK): count it as now
                        age = 0.0
                    if age <= 5 * HOUR:  # the minute starts inside the window
                        usage.tokens_5h += tok
                    if age <= 24 * HOUR:
                        usage.tokens_24h += tok
                    slot = int(age // HOUR)
                    if slot < 24:
                        hourly[23 - slot] += tok
                    day_slot = int(age // 86400)
                    if day_slot < WINDOW_DAYS:
                        daily[WINDOW_DAYS - 1 - day_slot] += tok
                    if age <= WINDOW_DAYS * 86400:
                        usage.tokens_7d += tok
                    if minute >= midnight:
                        usage.tokens_today += tok
                usage.last_event = max(usage.last_event, fs.last_event)
                if fs.limits and fs.limits_at > best_limit_at:
                    best_limit_at, usage.limits = fs.limits_at, fs.limits
            # a limit whose reset time already passed is stale.
            usage.hourly = hourly
            usage.daily = daily
            usage.limits = [lim for lim in usage.limits if lim.resets_at is None or lim.resets_at > now]
            out.append(usage)
        for p in list(self._state):
            if p not in alive:
                del self._state[p]
        return out

    def _update(self, src: Source, path: Path, st: os.stat_result, fs: FileState, now: float) -> None:
        if src.whole_file_json is not None:
            if fs.offset == st.st_mtime_ns or st.st_size > MAX_JSON_FILE:
                return
            try:
                with _open_regular(path) as f:
                    raw = f.read(MAX_JSON_FILE + 1)
                self._budget -= len(raw)
                doc = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                return  # probably being written right now: keep the last good numbers, try again later
            if not isinstance(doc, dict):
                return
            fresh = FileState(offset=st.st_mtime_ns)
            try:
                for ts, tok in src.whole_file_json(doc):
                    _add(fresh, ts, tok, now)
            except (TypeError, ValueError, OverflowError, AttributeError):
                return
            fs.offset, fs.buckets, fs.last_event = fresh.offset, fresh.buckets, fresh.last_event
            return

        if fs.inode != st.st_ino or st.st_size < fs.offset:  # new, rotated or truncated file
            # Start over: nothing from the old file (usage, last event, limits) is kept.
            fresh = FileState(inode=st.st_ino)
            fs.__dict__.update(fresh.__dict__)
        if st.st_size == fs.offset:
            return
        with _open_regular(path) as f:
            f.seek(fs.offset)
            chunk = f.read(min(MAX_READ, max(self._budget, 64 * 1024)))
        self._budget -= len(chunk)
        end = chunk.rfind(b"\n")
        if end < 0:
            if len(chunk) >= MAX_READ:  # a monster line: skip it
                fs.offset += len(chunk)
            return
        fs.offset += end + 1
        for raw in chunk[:end].split(b"\n"):
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(obj, dict):
                continue
            try:
                self._line(src, obj, fs, now)
            except (TypeError, ValueError, OverflowError, AttributeError):
                continue  # one odd line never costs the lines after it

    def _line(self, src: Source, obj: dict, fs: FileState, now: float) -> None:
        if src.event:
            ev = src.event(obj)
            if ev:
                ts, tok, key = ev
                if key is not None:
                    # A message can be logged several times while it streams.
                    # Count it once, and keep the largest usage that was logged.
                    first_ts, counted = fs.seen.get(key, (ts, 0))
                    fs.seen[key] = (first_ts, max(counted, tok))
                    if tok > counted:
                        _add(fs, first_ts, tok - counted, now)
                    return
                _add(fs, ts, tok, now)
        if src.limits:
            lim = src.limits(obj, now)
            if lim:
                fs.limits, fs.limits_at = lim, parse_ts(obj.get("timestamp")) or now


MAX_SEEN = 20000  # message keys remembered per file


def _prune(fs: FileState, before: float) -> None:
    """Forget usage and message keys older than the longest window, so a
    dashboard that runs for weeks does not keep growing."""
    for minute in [m for m in fs.buckets if m < before]:
        del fs.buckets[minute]
    old = [k for k, (first, _) in fs.seen.items() if first < before]
    for k in old:
        del fs.seen[k]
    if len(fs.seen) > MAX_SEEN:  # keep the newest keys
        keep = sorted(fs.seen.items(), key=lambda kv: kv[1][0])[-MAX_SEEN:]
        fs.seen = dict(keep)


def local_midnight(now: float) -> float:
    """Epoch seconds of the start of today in the local time zone."""
    lt = time.localtime(now)
    # mktime asks the time zone rules, so a day that changed to or from summer
    # time still starts at its real midnight (subtracting hours would be off by one).
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))


def _tilde(path: Path) -> str:
    """Show a path with ~ for the home folder."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _add(fs: FileState, ts: float, tokens: int, now: float) -> None:
    if not math.isfinite(ts) or ts > now + FUTURE_SLACK:
        return
    minute = int(ts // BUCKET * BUCKET)
    fs.buckets[minute] = fs.buckets.get(minute, 0) + tokens
    fs.last_event = max(fs.last_event, ts)


class SharedReader:
    """One UsageReader for every panel that needs the agents' logs.

    The agents and today panels both need the same numbers; reading the logs
    once for both halves the disk work. Panels run on their own threads, so
    the reader is behind a lock, and an answer younger than `max_age` is reused.
    """

    def __init__(self) -> None:
        self._reader = UsageReader()
        self._lock = threading.Lock()
        self._last: list[AgentUsage] = []
        self._at = float("-inf")

    def read(self, max_age: float = 0.0) -> list[AgentUsage]:
        with self._lock:
            # max_age 0 always reads: on Windows the clock can show no time passed between two calls.
            if max_age <= 0 or time.monotonic() - self._at > max_age:
                self._last = self._reader.read()
                self._at = time.monotonic()
            return copy.deepcopy(self._last)


_shared: SharedReader | None = None
_shared_lock = threading.Lock()


def shared_reader() -> SharedReader:
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = SharedReader()
        return _shared
