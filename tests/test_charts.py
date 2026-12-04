"""Tests for the text charts."""

from deskwatch.charts import sparkline


def test_sparkline_shapes():
    t = sparkline([0, 50, 100], 5)
    assert len(t.plain) == 5
    assert t.plain[:2] == "  "  # left padding where there is no data
    assert t.plain[-1] == "█"
    assert t.plain[-3] == "▁"  # an idle value still draws a mark
