"""Panel discovery.

Built-in panels are found automatically: every module inside
`deskwatch.panels` that defines a `Panel` subclass becomes a panel.
To add a panel, drop a file there. To remove one, delete the file.
Third-party packages can add panels through the `deskwatch.panels`
entry point group. A plugin is other people's code with no read-only
promise, so it is only loaded when you name it in DESKWATCH_PLUGINS
(a comma-separated list, or `all`).
"""

from __future__ import annotations

import importlib
import inspect
import os
import pkgutil
import sys
from importlib import metadata
from types import ModuleType

from deskwatch.panel import Panel

ENTRY_POINT_GROUP = "deskwatch.panels"


def allowed_plugins(env: dict | None = None) -> set[str] | None:
    """The plugin names DESKWATCH_PLUGINS turns on; None means all of them."""
    raw = (os.environ if env is None else env).get("DESKWATCH_PLUGINS", "")
    names = {x.strip() for x in raw.split(",") if x.strip()}
    return None if "all" in names else names


def plugins_off() -> list[str]:
    """Installed plugins that are not turned on (listing them loads nothing)."""
    allowed = allowed_plugins()
    if allowed is None:
        return []
    return sorted({ep.name for ep in _entry_points() if ep.name not in allowed})


def _panel_classes(module: ModuleType) -> list[type[Panel]]:
    """Concrete Panel subclasses defined in `module` itself.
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
    """Return {panel id: panel class}. A broken panel module is skipped
    with a warning on stderr; it never stops the others from loading.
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

    allowed = allowed_plugins()
    for ep in _entry_points():
        if allowed is not None and ep.name not in allowed:
            continue  # not turned on: its code is never imported
        try:
            cls = ep.load()
        except Exception as exc:  # noqa: BLE001
            _warn(f"panel plugin '{ep.name}' failed to load: {exc}")
            continue
        if inspect.isclass(cls) and issubclass(cls, Panel) and cls.id:
            panels.setdefault(cls.id, cls)
        else:
            _warn(f"panel plugin '{ep.name}' is not a Panel subclass")

    return dict(sorted(panels.items(), key=lambda kv: (kv[1].rank, kv[0])))


def _entry_points():
    """Entry points of the plugin group, on both old and new Python versions."""
    eps = metadata.entry_points()
    if hasattr(eps, "select"):  # Python 3.10+
        return eps.select(group=ENTRY_POINT_GROUP)
    return eps.get(ENTRY_POINT_GROUP, [])  # Python 3.9


def _warn(message: str) -> None:
    print(f"deskwatch: warning: {message}", file=sys.stderr)
