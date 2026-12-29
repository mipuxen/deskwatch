"""Panel base class and the background worker that feeds it.

Every panel is one module with one `Panel` subclass. A panel only has to
know two things: how to collect its data (read-only) and how to draw it.
"""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch.i18n import age, t


class Panel(ABC):
    """Base class for all panels.

    Subclasses must set `id` and `title` and implement `collect` and
    `render`. `collect` runs in a background thread and MUST be read-only:
        it must never modify, delete or send anything.
    """

    # Unique short name, used in config and on the command line.
    id: str = ""

    # Text shown in the panel's title bar.
    title: str = ""

    # Where the panel sits in the grid: lower comes first (ties: by id).
    rank: int = 100

    # Seconds between two `collect` calls.
    refresh_interval: float = 2.0
    # True when a value (CPU percent) is a difference between two readings, so a
    # one-shot view must collect twice. The others are read once.
    needs_two_samples: bool = False

    def display_title(self) -> str:
        """The title in the current language (falls back to `title`)."""
        key = f"panel.{self.id}.title"
        text = t(key)
        return self.title if text == key else text

    @abstractmethod
    def collect(self) -> Any:
        """Gather fresh data. Runs off the UI thread. Read-only.
        """

    @abstractmethod
    def render(self, data: Any, width: int, height: int) -> RenderableType:
        """Draw `data` (the last `collect` result) into the given space.
        """

    def summary(self, data: Any) -> str:
        """One short line shown when the panel is collapsed.
        """
        return ""

    def status(self, data: Any) -> str | Text:
        """Short text for the compact modes (`deskwatch status` and `--compact`).

        Defaults to the collapsed summary; override it when the compact
        view needs something different.
        """
        return self.summary(data)

    def brief(self, data: Any) -> str | Text:
        """Even shorter than `status`, for the summary row at the top of the dashboard.

        Defaults to `status`; override it when `status` can get long.
        """
        return self.status(data)

    def alert(self, data: Any) -> str | None:
        """None, "warn" or "bad" (see `deskwatch.limits`).

        A panel that reports a level gets a yellow or red frame, so a limit
        that is close stands out even when the panel is collapsed.
        """
        return None


@dataclass
class Snapshot:
    """The latest result of a panel's `collect`, or the error it raised.
    """

    data: Any = None
    error: str | None = None
    updated_at: float | None = None


class PanelWorker:
    """Runs one panel's `collect` on a daemon thread.

    A slow or crashing panel can never freeze or kill the dashboard:
        errors are caught and shown inside that panel only.
    """

    def __init__(self, panel: Panel) -> None:
        self.panel = panel
        self._snapshot = Snapshot()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def snapshot(self) -> Snapshot:
        with self._lock:
            return self._snapshot

    def collect_once(self) -> None:
        """One collect cycle. Public so tests can call it without threads.
        """
        try:
            snap = Snapshot(data=self.panel.collect(), updated_at=time.time())
        except Exception as exc:  # noqa: BLE001 - a panel must never crash the app
            # Keep the last good data so the panel does not go blank.
            old = self.snapshot
            snap = Snapshot(
                data=old.data,
                error=_error_text(exc),
                updated_at=old.updated_at,
            )
        with self._lock:
            self._snapshot = snap

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._run, name=f"deskwatch-{self.panel.id}", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        interval = max(0.2, float(self.panel.refresh_interval))
        while not self._stop.is_set():
            self.collect_once()
            self._stop.wait(interval)


def render_body(worker: PanelWorker, width: int, height: int) -> RenderableType:
    """Safely render a panel body; a render error becomes a message.
    """
    snap = worker.snapshot
    if snap.updated_at is None and snap.error is None:
        return Text(t("common.loading"), style="dim")
    if snap.data is None and snap.error is not None:
        return Text(snap.error, style="red")
    stale = snap.error is not None
    try:
        body = worker.panel.render(snap.data, width, max(1, height - stale))
    except Exception as exc:  # noqa: BLE001
        return Text("render error: " + _error_text(exc), style="red")
    if not stale:
        return body
    # The last collect failed: say the numbers below are old, and why.
    since = time.time() - (snap.updated_at or time.time())
    note = Text(t("common.stale", age=age(max(60, since))), style="yellow", no_wrap=True, overflow="ellipsis")
    note.append(f" · {snap.error}", style="dim")
    return Group(note, body)


def _error_text(exc: BaseException) -> str:
    """An exception as one short, safe line: a message can hold a file name or
    output from another program, with line breaks or terminal escape codes."""
    text = sanitize(f"{type(exc).__name__}: {exc}".replace("\n", " "))
    return text if len(text) <= 200 else text[:199] + "…"


def safe_summary(worker: PanelWorker) -> str:
    """Collapsed-line text that can never raise.
    """
    snap = worker.snapshot
    if snap.data is None:
        return snap.error or t("common.loading")
    try:
        return worker.panel.summary(snap.data)
    except Exception:  # noqa: BLE001
        return ""


def safe_alert(worker: PanelWorker) -> str | None:
    """The panel's alert level, or None. Never raises."""
    snap = worker.snapshot
    if snap.data is None:
        return None
    try:
        value = worker.panel.alert(snap.data)
    except Exception:  # noqa: BLE001
        return None
    return value if value in ("warn", "bad") else None


_CONTROL_CHARS = {c: None for c in list(range(0, 32)) + [127] + list(range(128, 160))}


def sanitize(value: object) -> str:
    """Strip control characters (including escape codes) from text that
    came from outside, so a file name, branch name or process name can
    never inject terminal escape sequences.
    """
    return str(value).translate(_CONTROL_CHARS)
