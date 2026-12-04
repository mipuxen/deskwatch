"""Tests for panels, registry, layout and input parsing."""

import io
import subprocess
import sys

from rich.console import Console

from deskwatch.layout import DashState, compose, hit_test
from deskwatch.panel import Panel, PanelWorker, sanitize
from deskwatch.panels.system import SystemPanel, parse_cpu_times, parse_meminfo
from deskwatch.registry import discover
from deskwatch.terminal import parse


class Boom(Panel):
    id, title = "boom", "Boom"

    def collect(self):
        raise RuntimeError("nope")

    def render(self, data, width, height):
        return "x"


class Ok(Panel):
    id, title = "ok", "Ok"

    def collect(self):
        return 1

    def render(self, data, width, height):
        return f"value {data}"

    def summary(self, data):
        return "sum"


def make(*panels):
    workers = {p.id: PanelWorker(p) for p in panels}
    for w in workers.values():
        w.collect_once()
    return workers


def screen(state, workers, w=100, h=20):
    console = Console(width=w, height=h, file=io.StringIO(), force_terminal=False)
    scr, hits = compose(state, workers, console, w, h)
    text = "\n".join("".join(s.text for s in line) for line in scr.lines)
    return text, hits


def test_discovers_system_panel():
    assert "system" in discover()


def test_failing_panel_is_contained():
    w = PanelWorker(Boom())
    w.collect_once()
    assert "RuntimeError" in w.snapshot.error


def test_sanitize_strips_escape_codes():
    assert sanitize("a\x1b[31mb\x07\n") == "a[31mb"


def test_proc_parsers():
    assert parse_cpu_times("cpu 10 0 10 70 10 0 0 0\n") == (80, 100)
    assert parse_cpu_times("garbage") is None
    assert parse_meminfo("MemTotal: 1000 kB\nMemAvailable: 400 kB\n") == (1024000, 614400)
    assert parse_meminfo("") is None


def test_system_panel_collects_and_renders():
    p = SystemPanel()
    data = p.collect()
    assert p.render(data, 80, 8) is not None
    assert isinstance(p.summary(data), str)


def test_all_panels_visible_by_default_in_two_columns():
    workers = make(Ok(), Boom())
    text, _ = screen(DashState(order=["ok", "boom"]), workers)
    assert "Ok" in text and "Boom" in text
    top = text.splitlines()[0]
    assert top.count("╭") == 2


def test_narrow_terminal_uses_one_column():
    workers = make(Ok(), Boom())
    text, _ = screen(DashState(order=["ok", "boom"]), workers, w=60)
    assert text.splitlines()[0].count("╭") == 1


def test_click_icons():
    workers = make(Ok(), Boom())
    state = DashState(order=["ok", "boom"])
    _, hits = screen(state, workers)
    top = screen(state, workers)[0].splitlines()[0]
    x = top.index("▾")  # first panel's collapse icon
    hit = hit_test(hits, x, 0)
    assert (hit.action, hit.panel_id) == ("collapse", "ok")
    state.apply(hit.action, hit.panel_id)
    text, _ = screen(state, workers)
    assert "sum" in text and "▸" in text
    x = top.index("□")
    hit = hit_test(hits, x, 0)
    state.apply(hit.action, hit.panel_id)
    assert state.visible() == ["ok"]


def test_hide_and_restore():
    workers = make(Ok(), Boom())
    state = DashState(order=["ok", "boom"])
    state.apply("hide", "ok")
    text, hits = screen(state, workers)
    assert "restore" in text and state.selected == "boom"
    chip = next(h for h in hits if h.action == "show")
    state.apply("show", chip.panel_id)
    assert state.visible() == ["ok", "boom"]


def test_parse_input():
    ev = parse("\x1b[<0;12;3M\x1b[<0;12;3mq\t\x1b[Z\x1b[A")
    assert [(e.kind, e.key or (e.x, e.y)) for e in ev] == [
        ("click", (11, 2)), ("key", "q"), ("key", "tab"), ("key", "shift-tab"), ("key", "up"),
    ]


def test_once_mode_runs():
    out = subprocess.run(
        [sys.executable, "-m", "deskwatch", "--once"], capture_output=True, text=True, timeout=30
    )
    assert out.returncode == 0 and "System" in out.stdout
    bad = subprocess.run([sys.executable, "-m", "deskwatch", "--panels", "nope"], capture_output=True, text=True)
    assert bad.returncode == 2


def test_old_python_gets_a_helpful_message():
    import pytest

    import deskwatch

    deskwatch.check_python((3, 9, 0))
    with pytest.raises(SystemExit) as exc:
        deskwatch.check_python((3, 8, 6))
    assert "3.9" in str(exc.value) and "3.8.6" in str(exc.value)


def test_mouse_support_detection():
    from deskwatch.terminal import mouse_supported

    assert mouse_supported({"TERM_PROGRAM": "iTerm.app"})
    assert not mouse_supported({"TERM_PROGRAM": "Apple_Terminal"})


def test_duplicate_panel_names_are_ignored():
    out = subprocess.run(
        [sys.executable, "-m", "deskwatch", "--once", "--panels", "system,system"],
        capture_output=True, text=True, timeout=30,
    )
    assert out.returncode == 0 and out.stdout.count("System") == 1
