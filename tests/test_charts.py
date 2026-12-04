"""Tests for the text charts."""

from deskwatch.charts import area_chart, sparkline


def plain(rows):
    return [r.plain for r in rows]


def test_sparkline_shapes():
    t = sparkline([0, 50, 100], 5)
    assert len(t.plain) == 5
    assert t.plain[:2] == "  "  # left padding where there is no data
    assert t.plain[-1] == "█"
    assert t.plain[-3] == "▁"  # an idle value still draws a mark


def test_area_chart_fills_from_bottom():
    rows = area_chart([100, 50, 0], width=3, height=2, vmax=100)
    top, bottom = plain(rows)
    assert top == "█  "
    assert bottom == "██ "


def test_area_chart_newest_on_the_right_and_stretch():
    rows = area_chart([100, 0], width=6, height=1, vmax=100, stretch=2)
    assert plain(rows) == ["  ██  "]


def test_area_chart_handles_gaps_and_zero_max():
    assert all(len(r.plain) == 4 for r in area_chart([None, 5], width=4, height=2, vmax=0))
