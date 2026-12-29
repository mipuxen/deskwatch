"""Tests for demo mode and the installer script."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deskwatch.demo import DEMO_PANELS
from deskwatch.layout import DashState, compose
from deskwatch.panel import PanelWorker

ROOT = Path(__file__).resolve().parent.parent


def test_demo_panels_render_everywhere_without_touching_the_machine(monkeypatch):
    import io

    from rich.console import Console

    # Demo mode must never read agent logs.
    monkeypatch.setattr("deskwatch.panels._agent_sources.find_files", lambda *a, **k: pytest.fail("disk read"))
    workers = {pid: PanelWorker(cls()) for pid, cls in DEMO_PANELS.items()}
    for w in workers.values():
        w.collect_once()
    for width, height in ((60, 12), (130, 44), (240, 60)):
        console = Console(width=width, height=height, file=io.StringIO())
        screen, _ = compose(DashState(order=list(workers)), workers, console, width, height)
        assert len(screen.lines) == height
    assert all(w.snapshot.error is None for w in workers.values())


def test_demo_flag_on_the_command_line():
    out = subprocess.run([sys.executable, "-m", "deskwatch", "--demo", "status"], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0
    assert "Codex CLI" in out.stdout and "5h 82%" in out.stdout


def test_installer_is_valid_posix_shell():
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no sh")
    assert subprocess.run([sh, "-n", str(ROOT / "install.sh")]).returncode == 0


def test_installer_stops_politely_without_python():
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no sh")
    out = subprocess.run([sh, str(ROOT / "install.sh")], capture_output=True, text=True, env={"PATH": "/nonexistent"})
    assert out.returncode == 1 and "Python 3.9" in out.stderr


def test_installer_path_step_is_idempotent_and_opt_out():
    text = (ROOT / "install.sh").read_text()
    # The rc file is only appended to when the line is not there yet, and the user can opt out.
    assert 'grep -qF "$LINE"' in text
    assert "DESKWATCH_NO_PATH" in text


def test_installer_reinstalls_instead_of_keeping_an_old_copy():
    text = (ROOT / "install.sh").read_text()
    # pip would skip a git URL whose version number did not change, so the install is forced;
    # the old copy is not removed first, so a failed update keeps the working one.
    assert "--force-reinstall" in text and "--no-cache-dir" in text
    assert "pip uninstall --quiet --yes deskwatch" not in text


def _summary_row(ids, width):
    import io

    from rich.console import Console

    from deskwatch.demo import DEMO_PANELS
    from deskwatch.layout import DashState, compose
    from deskwatch.panel import PanelWorker

    workers = {k: PanelWorker(DEMO_PANELS[k]()) for k in ids}
    for w in workers.values():
        w.collect_once()
    console = Console(width=width, height=40, file=io.StringIO())
    screen, _ = compose(DashState(order=list(workers)), workers, console, width, 40)
    return "".join(seg.text for seg in screen.lines[0])


def test_summary_row_fits_the_default_demo_panels_at_150_columns():
    # The GitHub panel is off by default, so it is not in the row.
    head = _summary_row(["system", "today", "agents", "git", "servers", "processes"], 150)
    assert all(word in head for word in ("CPU", "TODAY", "AI", "GIT", "PORTS", "⚠ Codex 5h 82%")) and "…" not in head


def test_summary_row_fits_every_demo_panel_at_190_columns():
    head = _summary_row(["system", "today", "agents", "git", "github", "servers", "processes"], 190)
    assert all(word in head for word in ("CPU", "TODAY", "AI", "GIT", "GH", "PORTS")) and "…" not in head


def test_no_color_flag_prints_without_color_codes(capsys, monkeypatch):
    from deskwatch.app import main

    monkeypatch.setenv("FORCE_COLOR", "1")  # make rich emit colors even though the output is captured
    monkeypatch.setenv("COLORTERM", "truecolor")
    assert main(["--demo", "--once", "--width", "100"]) == 0
    # Colors are on without the flag (truecolor, or the 16 standard colors where the terminal says it has only those).
    assert re.search(r"\x1b\[(?:[0-9;]*;)?(?:38;|3[0-7]m|9[0-7]m)", capsys.readouterr().out)
    assert main(["--demo", "--once", "--no-color", "--width", "100"]) == 0
    out = capsys.readouterr().out
    assert "System" in out
    assert not re.search(r"\x1b\[(?:[0-9;]*;)?(?:38;|3[0-7]m|9[0-7]m)", out)


@pytest.mark.skipif(sys.platform == "win32", reason="install.sh is for macOS and Linux; Windows sh shows paths as /c/...")
def test_installer_warns_about_other_copies_on_path(tmp_path):
    # An older deskwatch earlier on PATH would hide the new one; the scan names it.
    sh = shutil.which("sh")
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    for d in (old, new):
        exe = d / "deskwatch"
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
    text = (ROOT / "install.sh").read_text()
    scan = text[text.index("FOUND_OTHER=0") : text.index('say ""\nsay "Done.')]
    script = 'say() { printf "%s\\n" "$*"; }\n' + scan
    env = {"PATH": f"{old}:{new}:/usr/bin:/bin", "TARGET": str(new / "deskwatch")}
    out = subprocess.run([sh, "-c", f'TARGET="$TARGET"\n{script}'], capture_output=True, text=True, env=env)
    assert out.returncode == 0
    assert str(old / "deskwatch") in out.stdout and "runs this one first" in out.stdout
    assert str(new / "deskwatch") not in out.stdout


def test_version_shows_where_it_runs_from(capsys):
    from deskwatch import __version__
    from deskwatch.app import main

    assert main(["--version"]) == 0
    out = capsys.readouterr().out
    assert f"deskwatch {__version__}" in out and "from " in out


def test_demo_mode_never_runs_a_panel_that_has_no_demo_version(capsys, monkeypatch):
    from deskwatch import app
    from deskwatch.panel import Panel

    ran = []

    class Plugin(Panel):
        id, title = "plugin", "Plugin"

        def collect(self):
            ran.append(1)

        def render(self, data, width, height):
            return ""

    monkeypatch.setattr(app, "discover", lambda: {**{k: v for k, v in DEMO_PANELS.items()}, "plugin": Plugin})
    assert app.main(["--demo", "status"]) == 0
    assert not ran


def test_installer_can_pin_a_ref_and_refuses_odd_ones(tmp_path):
    if shutil.which("sh") is None:
        pytest.skip("no sh")
    text = (ROOT / "install.sh").read_text()
    assert 'REF="${DESKWATCH_REF:-main}"' in text and "@$REF" in text
    out = subprocess.run(["sh", str(ROOT / "install.sh")], capture_output=True, text=True,
                         env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "DESKWATCH_REF": "main;rm -rf ~"})
    assert out.returncode == 1 and "DESKWATCH_REF" in out.stderr
