"""Panel base class and the background worker that feeds it.

EN: Every panel is one module with one `Panel` subclass. A panel only has to
    know two things: how to collect its data (read-only) and how to draw it.
UZ: Har bir panel bitta modul va bitta `Panel` vorisidan iborat. Panel faqat
    ikki narsani bilishi kerak: ma'lumotni qanday yig'ish (faqat o'qish) va
    uni qanday chizish.
"""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from rich.console import RenderableType
from rich.text import Text


class Panel(ABC):
    """Base class for all panels.

    EN: Subclasses must set `id` and `title` and implement `collect` and
        `render`. `collect` runs in a background thread and MUST be read-only:
        it must never modify, delete or send anything.
    UZ: Vorislar `id` va `title` ni belgilashi hamda `collect` va `render`
        ni yozishi shart. `collect` fon oqimida ishlaydi va FAQAT O'QISHI
        kerak: hech narsani o'zgartirmasligi, o'chirmasligi va yubormasligi
        shart.
    """

    # EN: Unique short name, used in config and on the command line.
    # UZ: Yagona qisqa nom, sozlamalarda va buyruq satrida ishlatiladi.
    id: str = ""

    # EN: Text shown in the panel's title bar.
    # UZ: Panel sarlavhasida ko'rsatiladigan matn.
    title: str = ""

    # EN: Seconds between two `collect` calls.
    # UZ: Ikki `collect` chaqiruvi orasidagi soniyalar.
    refresh_interval: float = 2.0

    @abstractmethod
    def collect(self) -> Any:
        """EN: Gather fresh data. Runs off the UI thread. Read-only.
        UZ: Yangi ma'lumot yig'adi. UI oqimidan tashqarida ishlaydi. Faqat o'qiydi.
        """

    @abstractmethod
    def render(self, data: Any, width: int, height: int) -> RenderableType:
        """EN: Draw `data` (the last `collect` result) into the given space.
        UZ: `data` ni (oxirgi `collect` natijasi) berilgan joyga chizadi.
        """

    def summary(self, data: Any) -> str:
        """EN: One short line shown when the panel is collapsed.
        UZ: Panel yig'ilganda ko'rsatiladigan bitta qisqa satr.
        """
        return ""


@dataclass
class Snapshot:
    """EN: The latest result of a panel's `collect`, or the error it raised.
    UZ: Panelning oxirgi `collect` natijasi yoki u bergan xato.
    """

    data: Any = None
    error: str | None = None
    updated_at: float | None = None


class PanelWorker:
    """Runs one panel's `collect` on a daemon thread.

    EN: A slow or crashing panel can never freeze or kill the dashboard:
        errors are caught and shown inside that panel only.
    UZ: Sekin yoki xato bergan panel boshqaruv panelini hech qachon
        qotirmaydi va to'xtatmaydi: xatolar ushlanadi va faqat o'sha panel
        ichida ko'rsatiladi.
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
        """EN: One collect cycle. Public so tests can call it without threads.
        UZ: Bitta yig'ish sikli. Testlar oqimsiz chaqira olishi uchun ochiq.
        """
        try:
            snap = Snapshot(data=self.panel.collect(), updated_at=time.time())
        except Exception as exc:  # noqa: BLE001 - a panel must never crash the app
            # EN: Keep the last good data so the panel does not go blank.
            # UZ: Panel bo'sh qolmasligi uchun oxirgi yaxshi ma'lumot saqlanadi.
            old = self.snapshot
            snap = Snapshot(
                data=old.data,
                error=f"{type(exc).__name__}: {exc}",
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
    """EN: Safely render a panel body; a render error becomes a message.
    UZ: Panel ichini xavfsiz chizadi; chizishdagi xato xabarga aylanadi.
    """
    snap = worker.snapshot
    if snap.updated_at is None and snap.error is None:
        return Text("loading…", style="dim")
    if snap.data is None and snap.error is not None:
        return Text(snap.error, style="red")
    try:
        return worker.panel.render(snap.data, width, height)
    except Exception as exc:  # noqa: BLE001
        return Text(f"render error: {type(exc).__name__}: {exc}", style="red")


def safe_summary(worker: PanelWorker) -> str:
    """EN: Collapsed-line text that can never raise.
    UZ: Hech qachon xato bermaydigan yig'ilgan satr matni.
    """
    snap = worker.snapshot
    if snap.data is None:
        return snap.error or "loading…"
    try:
        return worker.panel.summary(snap.data)
    except Exception:  # noqa: BLE001
        return ""


_CONTROL_CHARS = {c: None for c in list(range(0, 32)) + [127] + list(range(128, 160))}


def sanitize(value: object) -> str:
    """EN: Strip control characters (including escape codes) from text that
        came from outside, so a file name, branch name or process name can
        never inject terminal escape sequences.
    UZ: Tashqaridan kelgan matndan boshqaruv belgilarini (escape kodlar bilan)
        olib tashlaydi, shunda fayl, branch yoki jarayon nomi terminalga
        buyruq kiritib yubora olmaydi.
    """
    return str(value).translate(_CONTROL_CHARS)
