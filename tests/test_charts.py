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


def test_spread_fills_the_width():
    from deskwatch.charts import spread

    assert len(spread([10, 20], 9)) == 9
    assert spread([10, 20], 3) == [10, 15, 20]
    assert spread([7], 4) == [7, 7, 7, 7]
    assert spread(list(range(10)), 4) == [6, 7, 8, 9]  # long series scrolls
    assert spread([], 3) == [None, None, None]


def test_smooth_chart_spans_the_whole_width():
    rows = area_chart([50, 60, 70], width=30, height=3, vmax=100, smooth=True)
    assert all(len(r.plain) == 30 and not r.plain.startswith(" ") for r in rows[-1:])


def test_blend_colors():
    from deskwatch.charts import blend

    assert blend("#000000", "#ffffff", 0.5) == "#808080"
    assert blend("#102030", "#102030", 0.7) == "#102030"
