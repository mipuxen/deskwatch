"""Small formatting and parsing helpers that every panel leans on."""

from pathlib import Path

from deskwatch.panels.agents import short, until
from deskwatch.panels.git import _paths_from, ago
from deskwatch.panels.system import _duration, _gib


def test_short_token_counts():
    assert short(0) == "0"
    assert short(950) == "950"
    assert short(12_345) == "12.3k"
    assert short(4_500_000) == "4.5M"


def test_time_until_reset():
    assert until(5 * 3600 + 120, 0) == "5h 2m"
    assert until(2 * 86400 + 3 * 3600, 0) == "2d 3h"
    assert until(-50, 0) == "0h 0m"  # a reset time in the past never goes negative


def test_age_of_a_commit():
    assert ago(100, 100) == "now"
    assert ago(0, 59) == "now"
    assert ago(0, 120) == "2m"
    assert ago(0, 3 * 3600) == "3h"
    assert ago(0, 2 * 86400) == "2d"
    assert ago(100, 0) == "now"  # a commit dated in the future


def test_system_units():
    assert _gib(2**30) == "1.0G"
    assert _duration(59) == "0h 0m"
    assert _duration(3700) == "1h 1m"
    assert _duration(90_000) == "1d 1h"


def test_repo_list_file_ignores_comments_and_blank_lines():
    text = "# my repos\n\n/work/a   # main one\n  /work/b\n"
    assert _paths_from(text) == [Path("/work/a"), Path("/work/b")]


def test_repo_list_file_is_capped():
    assert len(_paths_from("\n".join(f"/p{i}" for i in range(500)))) == 50


def test_time_units_follow_the_language():
    from deskwatch import i18n

    try:
        i18n.setup("ru")
        assert until(5 * 3600 + 120, 0) == "5 ч 2 мин"
        assert ago(0, 15 * 86400) == "2 нед"
        assert i18n.window("7d") == "7 дн"
        i18n.setup("uz")
        assert _duration(90_000) == "1 kun 1 soat"
        assert ago(0, 10) == "hozir"
        i18n.setup("ko")
        assert i18n.window("5h") == "5시간"
        assert i18n.window("weekly") == "7일"
        assert i18n.window("monthly") == "monthly"  # unknown labels are shown as they are
    finally:
        i18n.setup("en")
