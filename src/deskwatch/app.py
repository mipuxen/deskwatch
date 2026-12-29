"""deskwatch command line entry point and main loop.

Builds the panels, runs one background worker per panel and redraws the
screen. All input is keyboard and mouse; nothing is written to disk and
nothing is sent over the network (the opt-in GitHub panel is the only exception).
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from rich.console import Console
from rich.live import Live

from deskwatch import __version__, compact, i18n
from deskwatch.layout import DashState, Screen, compose, hit_test
from deskwatch.panel import PanelWorker
from deskwatch.registry import discover, plugins_off
from deskwatch.terminal import Terminal, mouse_supported


def version_text() -> str:
    """Version plus the folder this copy runs from.

    Two installs (for example an old global one and a new venv) can both say
    the same version; the folder shows which one the shell actually started.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    return f"deskwatch {__version__}\nfrom {here}\npython {sys.version.split()[0]} at {sys.executable}"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="deskwatch",
        description="One terminal dashboard for AI agents, git repos, servers and system stats. "
        "Read-only: nothing is deleted, and nothing leaves your machine unless you turn on --github.",
    )
    p.add_argument(
        "command",
        nargs="?",
        choices=["status"],
        help="`status` prints a one-line summary and exits (for tmux or a shell prompt)",
    )
    p.add_argument("--compact", action="store_true", help="small live strip instead of the full dashboard (Ctrl+C quits)")
    p.add_argument(
        "--lang",
        metavar="CODE",
        help="interface language (en, uz, ru, ko, or a pack you added); default: from the system locale",
    )
    p.add_argument(
        "--git-path",
        metavar="DIR",
        action="append",
        help="folder with git repos for the git panel (repeat it for more); replaces the default search",
    )
    p.add_argument(
        "--github",
        action="store_true",
        help="turn on the GitHub panel: it asks api.github.com for your PRs and reviews (read-only; "
        "token from GH_TOKEN, GITHUB_TOKEN or `gh auth token`, kept in memory only)",
    )
    p.add_argument("--demo", action="store_true", help="show made-up data instead of reading this machine")
    p.add_argument("--list", action="store_true", help="list available panels and exit")
    p.add_argument("--panels", metavar="ID,ID", help="show only these panels, in this order")
    p.add_argument("--once", action="store_true", help="print one snapshot and exit (no live mode)")
    p.add_argument("--width", type=int, default=None, help="with --once: snapshot width in columns (default: terminal width)")
    p.add_argument("--no-color", action="store_true", help="no colors, only bold and dim (NO_COLOR does the same)")
    p.add_argument("--version", action="store_true", help="show the version and where this copy is installed")
    return p


def _utf8_output() -> None:
    """Make stdout able to print the box and bar characters.

    On Windows a pipe or file gets the old ANSI code page (cp1252), which has no
    "│" or "●", so `deskwatch status > file` would crash. UTF-8 can print them all.
    """
    stream = sys.stdout
    encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
    if encoding != "utf8" and hasattr(stream, "reconfigure"):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)
    if args.version:
        print(version_text())
        return 0
    shown = i18n.setup(args.lang)
    if args.lang and shown != args.lang.strip().lower():
        print(f"deskwatch: unknown language '{args.lang}'. available: {', '.join(i18n.available())}", file=sys.stderr)
        return 2
    if args.git_path:
        os.environ["DESKWATCH_REPOS"] = os.pathsep.join(args.git_path)
    if args.github:
        os.environ["DESKWATCH_GITHUB"] = "1"
    available = discover()
    if args.demo:
        from deskwatch.demo import DEMO_PANELS

        # Demo mode reads nothing real: a panel without a demo version (a plugin) is left out.
        available = {pid: DEMO_PANELS[pid] for pid in available if pid in DEMO_PANELS}

    if args.list:
        for pid, cls in available.items():
            print(f"{pid}\t{cls.title}")
        for name in plugins_off():
            print(f"{name}\t(plugin, off: set DESKWATCH_PLUGINS={name} to load it)")
        return 0

    if args.panels:
        wanted = list(dict.fromkeys(x.strip() for x in args.panels.split(",") if x.strip()))
        unknown = [x for x in wanted if x not in available]
        if unknown:
            print(f"deskwatch: unknown panel(s): {', '.join(unknown)}", file=sys.stderr)
            print(f"available: {', '.join(available)}", file=sys.stderr)
            return 2
    else:
        wanted = list(available)
    if not wanted:
        print("deskwatch: no panels available", file=sys.stderr)
        return 1
    workers = {pid: PanelWorker(available[pid]()) for pid in wanted}
    state = DashState(order=wanted, mouse=mouse_supported())
    console = Console(no_color=True) if args.no_color else Console()

    if args.command == "status":
        compact.warm_up(workers)
        print(compact.status_line(workers))
        return 0
    if args.compact:
        compact.warm_up(workers)
        if args.once or not console.is_terminal:  # a pipe or --once gets one strip, not a loop
            width = _once_width(args, console)
            console.print(compact.strip(workers, width), crop=False, soft_wrap=True)
            return 0
        return compact.run_strip(console, workers)

    if args.once or not Terminal.supported():
        return _once(args, console, state, workers)
    return _live(console, state, workers)


def _once_width(args: argparse.Namespace, console: Console) -> int:
    """--width wins when given, also on a terminal; otherwise the terminal's width, or 100."""
    if args.width is not None:
        return max(40, args.width)
    return console.width if console.is_terminal else 100


def _once(args: argparse.Namespace, console: Console, state: DashState, workers: dict[str, PanelWorker]) -> int:
    compact.warm_up(workers)
    width = _once_width(args, console)
    height = console.height if console.is_terminal else 14 * (len(workers) // 2 + 1)
    screen, _ = compose(state, workers, console, width, height)
    # A snapshot is not a live screen: drop the empty rows under the panels
    # and the key help (keys do nothing here), and end with a newline so the
    # shell prompt starts on its own line.
    lines = screen.lines[:-1]
    while lines and not "".join(seg.text for seg in lines[-1]).strip():
        lines.pop()
    console.print(Screen(lines), crop=False)  # --width may be wider than the console
    console.line()
    return 0


def _live(console: Console, state: DashState, workers: dict[str, PanelWorker]) -> int:
    for w in workers.values():
        w.start()
    try:
        with Terminal() as term, Live(console=console, screen=True, auto_refresh=False) as live:
            last = (0, 0)
            next_draw = 0.0
            while True:
                size = console.size
                now = time.monotonic()
                if now >= next_draw or size != last:
                    screen, hits = compose(state, workers, console, size.width, size.height)
                    live.update(screen, refresh=True)
                    last, next_draw = size, now + 0.5
                for ev in term.read(0.1):
                    if ev.kind == "key":
                        if _key(state, ev.key) == "quit":
                            return 0
                    else:
                        hit = hit_test(hits, ev.x, ev.y)
                        if hit:
                            state.apply(hit.action, hit.panel_id)
                    next_draw = 0.0
    except KeyboardInterrupt:
        return 0
    finally:
        for w in workers.values():
            w.stop()


def _key(state: DashState, key: str) -> str | None:
    sel = state.selected
    if key == "q":
        return "quit"
    if key in ("tab", "right", "down"):
        state.move_selection(1)
    elif key in ("shift-tab", "left", "up"):
        state.move_selection(-1)
    elif key == "l":
        i18n.next_language()
    elif key == "esc":
        state.enlarged = None
    elif key == "a":
        for pid in list(state.hidden):
            state.show(pid)
    elif sel is not None:
        if key in ("c", " ", "enter"):
            state.apply("collapse", sel)
        elif key in ("f", "e"):
            state.apply("enlarge", sel)
        elif key == "x":
            state.apply("hide", sel)
    return None


if __name__ == "__main__":
    raise SystemExit(main())
