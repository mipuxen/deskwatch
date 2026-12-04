"""Panel discovery.

EN: Built-in panels are found automatically: every module inside
    `deskwatch.panels` that defines a `Panel` subclass becomes a panel.
    To add a panel, drop a file there. To remove one, delete the file.
    Third-party packages can add panels through the `deskwatch.panels`
    entry point group.
UZ: Ichki panellar avtomatik topiladi: `deskwatch.panels` ichidagi `Panel`
    vorisi bor har bir modul panelga aylanadi. Panel qo'shish uchun o'sha
    yerga fayl qo'ying. Olib tashlash uchun faylni o'chiring. Tashqi
    paketlar `deskwatch.panels` entry point guruhi orqali panel qo'sha oladi.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import sys
from importlib import metadata
from types import ModuleType

from deskwatch.panel import Panel

ENTRY_POINT_GROUP = "deskwatch.panels"


def _panel_classes(module: ModuleType) -> list[type[Panel]]:
    """EN: Concrete Panel subclasses defined in `module` itself.
    UZ: Aynan shu `module` ichida e'lon qilingan tayyor Panel vorislari.
    """
    found = []
    for obj in vars(module).values():
        if (
            inspect.isclass(obj)
            and issubclass(obj, Panel)
            and not inspect.isabstract(obj)
            and obj.__module__ == module.__name__
            and obj.id
        ):
            found.append(obj)
    return found


def discover(package: str = "deskwatch.panels") -> dict[str, type[Panel]]:
    """EN: Return {panel id: panel class}. A broken panel module is skipped
        with a warning on stderr; it never stops the others from loading.
    UZ: {panel id: panel klassi} ni qaytaradi. Buzilgan panel moduli stderr
        ga ogohlantirish bilan o'tkazib yuboriladi; u boshqalarning
        yuklanishiga hech qachon xalaqit bermaydi.
    """
    panels: dict[str, type[Panel]] = {}

    pkg = importlib.import_module(package)
    for info in sorted(pkgutil.iter_modules(pkg.__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        try:
            module = importlib.import_module(f"{package}.{info.name}")
        except Exception as exc:  # noqa: BLE001
            _warn(f"panel module '{info.name}' failed to load: {exc}")
            continue
        for cls in _panel_classes(module):
            panels.setdefault(cls.id, cls)

    for ep in metadata.entry_points(group=ENTRY_POINT_GROUP):
        try:
            cls = ep.load()
        except Exception as exc:  # noqa: BLE001
            _warn(f"panel plugin '{ep.name}' failed to load: {exc}")
            continue
        if inspect.isclass(cls) and issubclass(cls, Panel) and cls.id:
            panels.setdefault(cls.id, cls)
        else:
            _warn(f"panel plugin '{ep.name}' is not a Panel subclass")

    return panels


def _warn(message: str) -> None:
    print(f"deskwatch: warning: {message}", file=sys.stderr)
