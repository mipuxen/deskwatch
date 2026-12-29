"""Tests for translations: coverage, safety and layout with wide characters."""

import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from rich.cells import cell_len
from rich.console import Console

from deskwatch import i18n
from deskwatch.demo import DEMO_PANELS
from deskwatch.layout import DashState, compose
from deskwatch.panel import PanelWorker

SRC = Path(i18n.__file__).parent


@pytest.fixture(autouse=True)
def restore_language():
    yield
    i18n.setup("en")


def test_every_bundled_pack_is_complete_and_valid():
    base = json.loads((i18n.BUNDLED_DIR / "en.json").read_text(encoding="utf-8"))
    for code in ("uz", "ru", "ko"):
        data = json.loads((i18n.BUNDLED_DIR / f"{code}.json").read_text(encoding="utf-8"))
        plain = {k for k in data if "#" not in k}
        assert plain == {k for k in base if "#" not in k}, f"{code}: keys differ from English"
        assert i18n.validate(data, base) == data, f"{code}: has entries that fail the safety checks"


def test_every_key_used_in_the_code_exists():
    base = set(i18n.keys())
    used = set()
    for path in SRC.rglob("*.py"):
        used |= set(re.findall(r'\bt\(\s*"([a-z_]+\.[a-z_0-9.]+)"', path.read_text(encoding="utf-8")))
    used |= {f"panel.{pid}.title" for pid in DEMO_PANELS}
    assert used and used <= base, used - base


def test_plural_rules():
    assert [i18n.plural_form("en", n) for n in (0, 1, 2, 11)] == ["other", "one", "other", "other"]
    ru = {n: i18n.plural_form("ru", n) for n in (1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 101, 111)}
    assert ru == {1: "one", 2: "few", 4: "few", 5: "many", 11: "many", 12: "many", 14: "many",
                  21: "one", 22: "few", 25: "many", 101: "one", 111: "many"}
    assert i18n.plural_form("uz", 1) == i18n.plural_form("ko", 5) == "other"


def test_plural_forms_are_checked_and_used(tmp_path):
    base = {"a": "{n} files"}
    data = {"a": "{n} файлов", "a#one": "{n} файл", "a#few": "{n} файла", "a#lots": "x", "b#one": "x", "a#many": "{m}"}
    assert i18n.validate(data, base) == {"a": "{n} файлов", "a#one": "{n} файл", "a#few": "{n} файла"}
    i18n.setup("ru")
    assert i18n.t("git.conflicts", n=1) == "1 конфликт"
    assert i18n.t("git.conflicts", n=3) == "3 конфликта"
    assert i18n.t("git.conflicts", n=7) == "7 конфликтов"
    assert i18n.t("today.commits", count=22) == "коммита"
    i18n.setup("en")
    assert i18n.t("git.conflicts", n=1) == "1 conflict"
    assert i18n.t("git.conflicts", n=2) == "2 conflicts"
    i18n.setup("uz")
    assert i18n.t("git.conflicts", n=1) == "1 to'qnashuv"  # Uzbek keeps the noun as it is
    assert "#" not in "".join(i18n.keys())


def test_unsafe_entries_are_dropped():
    base = {"a": "hello {name}", "b": "plain", "c": "{x}"}
    data = {
        "a": "salom {name.__class__}",  # attribute access
        "b": "x" * 400,  # too long
        "c": "{x!r} {y}",  # conversion and an unknown field
        "zzz": "not in the base pack",
        "d": 5,
    }
    assert i18n.validate(data, base) == {}
    ok = i18n.validate({"a": "salom {name}", "b": "a\x1b[31mb\x07"}, base)
    assert ok == {"a": "salom {name}", "b": "a[31mb"}  # escape characters stripped
    assert i18n.validate({"a": "{name:>10}"}, base) == {}  # format spec
    assert i18n.validate({"a": "{0}"}, base) == {}  # positional field


def test_user_pack_is_loaded_but_checked(tmp_path):
    folder = tmp_path / "deskwatch" / "lang"
    folder.mkdir(parents=True)
    (folder / "de.json").write_text(json.dumps({"bar.restore": " zurück: ", "time.now": "jetzt", "x.unknown": "x"}), encoding="utf-8")
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    assert "de" in i18n.available(env)
    assert i18n.load("de", env) == {"bar.restore": " zurück: ", "time.now": "jetzt"}
    assert i18n.setup("de", env) == "de"
    assert i18n.t("time.now") == "jetzt"
    assert i18n.t("today.status_label") == "TODAY"  # missing in the pack: English


def test_bad_pack_files_are_ignored(tmp_path):
    folder = tmp_path / "deskwatch" / "lang"
    folder.mkdir(parents=True)
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    (folder / "fr.json").write_text("{not json")
    (folder / "it.json").write_text(json.dumps(["list", "not", "dict"]))
    (folder / "es.json").write_text(json.dumps({"time.now": "ahora", "pad": "x" * (i18n.MAX_FILE_BYTES + 1)}))
    real = tmp_path / "real.json"
    real.write_text(json.dumps({"time.now": "maintenant"}))
    (folder / "nl.json").symlink_to(real)
    for code in ("fr", "it", "es", "nl"):
        assert i18n.load(code, env) == {}, code
    assert i18n.setup("fr", env) == "en"


def test_language_codes_cannot_escape_the_folder():
    for bad in ("../ko", "ko/../en", "", "KO1", "k"):
        assert i18n.load(bad) == {}


def test_detection_order():
    assert i18n.detect({"LANG": "uz_UZ.UTF-8"}) == "uz"
    assert i18n.detect({"LC_ALL": "ru_RU.UTF-8", "LANG": "uz_UZ.UTF-8"}) == "ru"
    assert i18n.detect({"DESKWATCH_LANG": "ko", "LC_ALL": "ru_RU.UTF-8"}) == "ko"
    assert i18n.detect({"LANG": "C"}) == "en"
    assert i18n.detect({"LANG": "xx_YY"}) == "en"
    assert i18n.detect({"LANG": "ko_KR.UTF-8@x"}) == "ko"


def test_missing_placeholder_value_falls_back():
    assert i18n.t("agents.per_24h") == "agents.per_24h"  # the value is missing: show the key, never crash
    assert i18n.t("agents.per_24h", value="9k") == "9k/24h"
    assert i18n.t("no.such.key") == "no.such.key"


@pytest.mark.parametrize("code", ["en", "uz", "ru", "ko"])
def test_layout_stays_aligned_in_every_language(code):
    i18n.setup(code)
    workers = {pid: PanelWorker(cls()) for pid, cls in DEMO_PANELS.items()}
    for w in workers.values():
        w.collect_once()
    for width, height in ((100, 30), (60, 20), (130, 44)):
        console = Console(width=width, height=height, file=io.StringIO())
        screen, hits = compose(DashState(order=list(workers)), workers, console, width, height)
        for line in screen.lines:
            assert sum(seg.cell_length for seg in line) == width, (code, width)
        # the icons stay where the hit boxes say they are
        icon = next(h for h in hits if h.action == "collapse")
        top = "".join(seg.text for seg in screen.lines[icon.y])
        assert "▾" in top and cell_len(top[: top.index("▾")]) == icon.x0


def test_cli_language_flag():
    out = subprocess.run([sys.executable, "-m", "deskwatch", "--demo", "--lang", "ko", "--once"], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0 and "시스템" in out.stdout
    bad = subprocess.run([sys.executable, "-m", "deskwatch", "--lang", "../etc"], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert bad.returncode == 2 and "unknown language" in bad.stderr


@pytest.mark.parametrize("code", ["en", "uz", "ru", "ko"])
def test_columns_never_run_into_each_other_in_any_language(code):
    i18n.setup(code)
    workers = {pid: PanelWorker(cls()) for pid, cls in sorted(DEMO_PANELS.items(), key=lambda kv: kv[1].rank)}
    for w in workers.values():
        w.collect_once()
    labels = [i18n.t("servers.exposed_label"), i18n.t("servers.local_label")]
    for width, height in ((160, 40), (120, 30), (80, 24), (60, 20)):
        console = Console(width=width, height=height, file=io.StringIO())
        screen, _ = compose(DashState(order=list(workers)), workers, console, width, height)
        text = ["".join(seg.text for seg in line) for line in screen.lines]
        for line in text:
            for label in labels:
                at = line.find(label)
                # a port label is followed by a gap and then the process name
                if at != -1 and line[at - 7 : at].strip().isdigit():
                    assert line[at + len(label) : at + len(label) + 2] == "  ", (code, width, line)
        head = text[0] if height >= 14 else ""
        unit = i18n.t("agents.per_24h", value="").strip()  # the demo CPU can also read 24%, so count the unit text
        assert head.count(unit) <= 1, (code, head)  # "24h" is said once, not twice


def test_l_skips_a_pack_that_cannot_be_used(tmp_path, monkeypatch):
    folder = tmp_path / "deskwatch" / "lang"
    folder.mkdir(parents=True)
    (folder / "aa.json").write_text("{not json")
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    monkeypatch.setattr(i18n, "available", lambda env=None: ["en", "aa", "ko"])
    i18n.setup("en", env)
    try:
        assert i18n.next_language(env) == "ko"  # not stuck on English
    finally:
        i18n.setup("en")
