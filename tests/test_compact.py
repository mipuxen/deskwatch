"""Tests for the compact modes."""

import subprocess
import sys

from rich.text import Text

from deskwatch.compact import status_line, strip
from deskwatch.panel import Panel, PanelWorker


class Fancy(Panel):
    id, title = "fancy", "Fancy"

    def collect(self):
        return 1

    def render(self, data, width, height):
        return ""

    def status(self, data):
        return Text("fancy \x1b[31mred\x1b[0m")


class Plain(Panel):
    id, title = "plain", "Plain"

    def collect(self):
        return 1

    def render(self, data, width, height):
        return ""

    def summary(self, data):
        return "from summary"


class Broken(Panel):
    id, title = "broken", "Broken"

    def collect(self):
        raise RuntimeError("no")

    def render(self, data, width, height):
        return ""


def workers(*panels):
    out = {p.id: PanelWorker(p) for p in panels}
    for w in out.values():
        w.collect_once()
    return out


def test_status_line_joins_panels_and_strips_escapes():
    line = status_line(workers(Fancy(), Plain()))
    assert "\x1b" not in line and line.endswith("│ from summary")


def test_broken_panel_does_not_break_the_line():
    line = status_line(workers(Plain(), Broken()))
    assert line.startswith("from summary")
    assert "RuntimeError" in line


def test_strip_has_one_row_per_panel_and_fits_width():
    from rich.console import Console

    console = Console(width=10, file=__import__("io").StringIO(), force_terminal=False)
    console.print(strip(workers(Fancy(), Plain()), 10))
    rows = console.file.getvalue().splitlines()
    assert len(rows) == 2 and all(len(r) <= 10 for r in rows)


def test_status_command_prints_one_line():
    out = subprocess.run([sys.executable, "-m", "deskwatch", "status", "--panels", "system"], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0
    assert len(out.stdout.strip().splitlines()) == 1 and "CPU" in out.stdout


def test_compact_once_prints_one_strip_and_exits():
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-m", "deskwatch", "--demo", "--compact", "--once", "--no-color"],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert out.returncode == 0 and "CPU" in out.stdout


def test_warm_up_reads_twice_only_where_a_value_needs_two_readings():
    from deskwatch.compact import warm_up
    from deskwatch.panel import Panel, PanelWorker

    calls = {"cpu": 0, "git": 0}

    class Cpu(Panel):
        id, needs_two_samples = "cpu", True

        def collect(self):
            calls["cpu"] += 1

        def render(self, data, width, height):
            return ""

    class Git(Cpu):
        id, needs_two_samples = "git", False

        def collect(self):
            calls["git"] += 1

    warm_up({"cpu": PanelWorker(Cpu()), "git": PanelWorker(Git())})
    assert calls == {"cpu": 2, "git": 1}
