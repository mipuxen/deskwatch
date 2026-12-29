"""Raw keyboard and mouse input (POSIX).

Puts the terminal in cbreak mode, turns on SGR mouse reporting and
always restores everything on exit. Input is only ever read, never
executed or sent anywhere.
"""

from __future__ import annotations

import codecs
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


# The start of an escape sequence whose end has not arrived yet.
_PARTIAL = re.compile(r"\x1b(?:\[(?:<[\d;]*)?)?$")


def split_partial(data: str) -> tuple[str, str]:
    """(complete input, unfinished escape sequence at its end).

    A click or arrow key can arrive in two reads; parsing the first half on
    its own would turn the rest into stray key presses.
    """
    m = _PARTIAL.search(data)
    if m is None:
        return data, ""
    return data[: m.start()], data[m.start() :]


@dataclass(frozen=True)
class Event:
    kind: str  # "key" | "click"
    key: str = ""
    x: int = 0
    y: int = 0


def parse(data: str) -> list[Event]:
    """Turn raw terminal input into events. Unknown input is ignored.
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


def mouse_supported(env: dict[str, str] | None = None) -> bool:
    """False for terminals known to ignore mouse reporting.

    macOS Terminal.app does not send clicks to programs, so the click icons
    cannot work there; the keyboard shortcuts do the same things.
    """
    env = os.environ if env is None else env
    return env.get("TERM_PROGRAM") != "Apple_Terminal"


class Terminal:
    """Context manager around raw input."""

    def __init__(self) -> None:
        self._fd = sys.stdin.fileno()
        self._saved = None
        self._pending = ""  # an escape sequence still waiting for its end
        self._decoder = codecs.getincrementaldecoder("utf-8")("ignore")  # keeps a split character

    @staticmethod
    def supported() -> bool:
        return termios is not None and sys.stdin.isatty() and sys.stdout.isatty()

    def __enter__(self) -> Terminal:
        self._saved = termios.tcgetattr(self._fd)
        tty.setcbreak(self._fd)
        if mouse_supported():
            sys.stdout.write(MOUSE_ON)
            sys.stdout.flush()
        return self

    def __exit__(self, *exc: object) -> None:
        if mouse_supported():
            sys.stdout.write(MOUSE_OFF)
            sys.stdout.flush()
        if self._saved is not None:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)

    def read(self, timeout: float) -> list[Event]:
        ready, _, _ = select.select([self._fd], [], [], timeout)
        if not ready:
            # Nothing more came: a waiting ESC was the Esc key on its own.
            data, self._pending = self._pending, ""
            return parse(data)
        data, self._pending = split_partial(self._pending + self._decoder.decode(os.read(self._fd, 4096)))
        return parse(data)
