"""Raw keyboard and mouse input (POSIX).

EN: Puts the terminal in cbreak mode, turns on SGR mouse reporting and
    always restores everything on exit. Input is only ever read, never
    executed or sent anywhere.
UZ: Terminalni cbreak rejimiga o'tkazadi, SGR sichqoncha hisobotini yoqadi va
    chiqishda hammasini doim tiklaydi. Kiritilgan ma'lumot faqat o'qiladi,
    bajarilmaydi va hech qayoqqa yuborilmaydi.
"""

from __future__ import annotations

import os
import re
import select
import sys
from dataclasses import dataclass

try:
    import termios
    import tty
except ImportError:  # Windows
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

MOUSE_ON = "\x1b[?1000h\x1b[?1006h"
MOUSE_OFF = "\x1b[?1006l\x1b[?1000l"

_TOKEN = re.compile(r"\x1b\[<(\d+);(\d+);(\d+)([Mm])|\x1b\[([A-Z])|\x1b(?![\[])|.", re.S)


@dataclass(frozen=True)
class Event:
    kind: str  # "key" | "click"
    key: str = ""
    x: int = 0
    y: int = 0


def parse(data: str) -> list[Event]:
    """EN: Turn raw terminal input into events. Unknown input is ignored.
    UZ: Xom terminal kiritishini hodisalarga aylantiradi. Noma'lum kiritish e'tiborsiz.
    """
    events: list[Event] = []
    for m in _TOKEN.finditer(data):
        if m.group(1) is not None:
            button, x, y, kind = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4)
            if kind == "M" and button == 0:  # left button press
                events.append(Event("click", x=x - 1, y=y - 1))
        elif m.group(5) is not None:
            name = {"A": "up", "B": "down", "C": "right", "D": "left", "Z": "shift-tab"}.get(m.group(5))
            if name:
                events.append(Event("key", key=name))
        else:
            ch = m.group(0)
            if ch == "\x1b":
                events.append(Event("key", key="esc"))
            elif ch == "\t":
                events.append(Event("key", key="tab"))
            elif ch in "\r\n":
                events.append(Event("key", key="enter"))
            elif ch == "\x03":
                events.append(Event("key", key="q"))  # Ctrl+C quits cleanly
            elif ch.isprintable():
                events.append(Event("key", key=ch))
    return events


class Terminal:
    """EN: Context manager around raw input. UZ: Xom kiritish uchun kontekst menejeri."""

    def __init__(self) -> None:
        self._fd = sys.stdin.fileno()
        self._saved = None

    @staticmethod
    def supported() -> bool:
        return termios is not None and sys.stdin.isatty() and sys.stdout.isatty()

    def __enter__(self) -> "Terminal":
        self._saved = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)
        sys.stdout.write(MOUSE_ON)
        sys.stdout.flush()
        return self

    def __exit__(self, *exc: object) -> None:
        sys.stdout.write(MOUSE_OFF)
        sys.stdout.flush()
        if self._saved is not None:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)

    def read(self, timeout: float) -> list[Event]:
        ready, _, _ = select.select([self._fd], [], [], timeout)
        if not ready:
            return []
        return parse(os.read(self._fd, 4096).decode("utf-8", "ignore"))
