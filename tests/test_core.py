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
    top = next(line for line in text.splitlines() if "╭" in line)
    assert top.count("╭") == 2


def test_narrow_terminal_uses_one_column():
    workers = make(Ok(), Boom())
    text, _ = screen(DashState(order=["ok", "boom"]), workers, w=60)
    assert next(line for line in text.splitlines() if "╭" in line).count("╭") == 1


def test_click_icons():
    workers = make(Ok(), Boom())
    state = DashState(order=["ok", "boom"])
    _, hits = screen(state, workers)
    lines = screen(state, workers)[0].splitlines()
    top = next(line for line in lines if "╭" in line)
    y = lines.index(top)
    x = top.index("▾")  # first panel's collapse icon
    hit = hit_test(hits, x, y)
    assert (hit.action, hit.panel_id) == ("collapse", "ok")
    state.apply(hit.action, hit.panel_id)
    text, _ = screen(state, workers)
    assert "sum" in text and "▸" in text
    x = top.index("□")
    hit = hit_test(hits, x, y)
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
        [sys.executable, "-m", "deskwatch", "--once"], capture_output=True, text=True, encoding="utf-8", timeout=30
    )
    assert out.returncode == 0 and "System" in out.stdout
    bad = subprocess.run([sys.executable, "-m", "deskwatch", "--panels", "nope"], capture_output=True, text=True, encoding="utf-8")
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
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert out.returncode == 0 and out.stdout.count("System") == 1


def test_summary_row_on_tall_screens_only_and_panels_stay_compact():
    workers = make(Ok(), Boom())
    state = DashState(order=["ok", "boom"])
    tall, hits = screen(state, workers, h=30)
    short, _ = screen(state, workers, h=10)
    assert "─" * 20 in tall.splitlines()[1] and "─" * 20 not in short.splitlines()[1]
    # panels do not stretch over the whole height; clicks land on the shifted rows
    frame_rows = [i for i, line in enumerate(tall.splitlines()) if "╭" in line]
    assert frame_rows == [2] and all(h.y >= 2 for h in hits if h.action == "collapse")
    assert sum("│" in line for line in tall.splitlines()) < 20


def test_system_panel_shows_per_core_bars_when_the_room_it_asked_for_is_given():
    from deskwatch.panels.system import SystemPanel, SystemStats

    gib = 2**30
    data = SystemStats(cpu_percent=30.0, mem_total=16 * gib, mem_used=8 * gib, disk_total=gib, disk_used=1,
                       load=(1.0, 1.0, 1.0), uptime=3600, cores=[10.0 * i for i in range(10)])
    console = Console(width=120, file=io.StringIO())
    panel = SystemPanel()

    def lines(h):
        return console.render_lines(panel.render(data, 112, h), console.options.update_width(112), pad=False)

    natural = len(lines(200))
    assert natural >= 8  # bars, not one strip
    # given exactly the natural height, it draws the same thing: no fallback to the strip
    assert len(lines(natural)) == natural
    assert not any("cores" in "".join(s.text for s in line) for line in lines(natural))


def test_once_snapshot_ends_cleanly():
    out = subprocess.run(
        [sys.executable, "-m", "deskwatch", "--demo", "--once", "--width", "120", "--no-color"],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    lines = out.stdout.rstrip("\n").splitlines()
    assert out.stdout.endswith("\n")  # the shell prompt starts on its own line
    assert lines[-1].strip()  # no empty rows under the panels
    assert "q quit" not in out.stdout  # keys do nothing in a snapshot


def test_old_data_after_a_failed_collect_says_it_is_old():
    from deskwatch.panel import render_body

    p = Ok()
    w = PanelWorker(p)
    w.collect_once()
    p.collect = lambda: (_ for _ in ()).throw(OSError("disk gone"))
    w.collect_once()
    console = Console(width=80, file=io.StringIO(), force_terminal=False)
    with console.capture() as cap:
        console.print(render_body(w, 80, 5))
    out = cap.get()
    assert "value 1" in out and "old data" in out and "disk gone" in out


def test_once_width_is_honoured_on_a_terminal_too():
    import argparse

    from deskwatch.app import _once_width

    tty = Console(width=80, file=io.StringIO(), force_terminal=True)
    pipe = Console(width=80, file=io.StringIO(), force_terminal=False)
    assert _once_width(argparse.Namespace(width=150), tty) == 150
    assert _once_width(argparse.Namespace(width=None), tty) == 80
    assert _once_width(argparse.Namespace(width=None), pipe) == 100
    assert _once_width(argparse.Namespace(width=10), pipe) == 40


def test_a_click_split_over_two_reads_is_one_click():
    from deskwatch.terminal import split_partial

    done, rest = split_partial("q\x1b[<0;1")
    assert done == "q" and rest == "\x1b[<0;1"
    assert parse(rest + "2;3M") == [parse("\x1b[<0;12;3M")[0]]
    assert split_partial("ab") == ("ab", "")
    assert split_partial("\x1b") == ("", "\x1b")


def test_panels_that_do_not_fit_leave_no_click_targets():
    panels = []
    for i in range(8):
        p = Ok()
        p.id = f"p{i}"
        panels.append(p)
    workers = make(*panels)
    state = DashState(order=[p.id for p in panels])
    _, hits = screen(state, workers, w=60, h=12)
    panel_rows = 12 - 1 - 0  # the last row is the status bar; no summary row under 14 rows
    assert all(h.y < panel_rows for h in hits if h.action != "show")
    assert "p7" not in {h.panel_id for h in hits}


def test_tab_in_an_enlarged_panel_enlarges_the_next_one():
    state = DashState(order=["a", "b", "c"])
    state.apply("enlarge", "a")
    state.move_selection(1)
    assert state.selected == "b" and state.visible() == ["b"]


def test_a_crowded_summary_row_keeps_the_warning_in_view():
    from deskwatch.layout import _header

    class Calm(Ok):
        def brief(self, data):
            return "calm " + "x" * 30

    class Loud(Ok):
        def brief(self, data):
            return "LIMIT 97%"

        def alert(self, data):
            return "bad"

    panels = []
    for i in range(3):
        p = Calm()
        p.id = f"c{i}"
        panels.append(p)
    loud = Loud()
    loud.id = "loud"
    workers = make(*panels, loud)
    console = Console(width=60, file=io.StringIO())
    (row, _) = _header(console, workers, ["c0", "c1", "c2", "loud"], 60)
    assert "LIMIT 97%" in "".join(s.text for s in row)


def test_a_plugin_is_loaded_only_when_named(monkeypatch):
    from deskwatch import registry

    loaded = []

    class EP:
        name = "extra"

        def load(self):
            loaded.append(1)
            return Ok

    monkeypatch.setattr(registry, "_entry_points", lambda: [EP()])
    monkeypatch.delenv("DESKWATCH_PLUGINS", raising=False)
    assert "ok" not in registry.discover() and not loaded
    assert registry.plugins_off() == ["extra"]
    monkeypatch.setenv("DESKWATCH_PLUGINS", "extra")
    assert "ok" in registry.discover() and loaded
    monkeypatch.setenv("DESKWATCH_PLUGINS", "all")
    assert registry.plugins_off() == []


def test_an_error_message_cannot_draw_on_the_terminal():
    class Nasty(Ok):
        def collect(self):
            raise OSError("bad\x1b[2J file\nname " + "x" * 500)

    w = PanelWorker(Nasty())
    w.collect_once()
    err = w.snapshot.error
    assert "\x1b" not in err and "\n" not in err and len(err) <= 200


def test_status_prints_to_a_pipe_whatever_its_encoding():
    import os

    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}  # what a Windows pipe gets
    out = subprocess.run([sys.executable, "-m", "deskwatch", "--demo", "status"], capture_output=True, timeout=30, env=env)
    assert out.returncode == 0, out.stderr
    assert "│".encode() in out.stdout
