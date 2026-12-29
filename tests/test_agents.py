"""Tests for the agent log readers."""

import json
import time
from pathlib import Path

from deskwatch.panels._agent_sources import SOURCES, Source, UsageReader, claude_event, codex_event, codex_limits
from deskwatch.panels.agents import AgentsPanel, short


def write(path: Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def iso(offset: float = 0) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - offset))


def claude_line(i: int, out: int, offset: float = 0) -> dict:
    return {
        "type": "assistant",
        "requestId": f"r{i}",
        "timestamp": iso(offset),
        "message": {"id": f"m{i}", "usage": {"input_tokens": 10, "output_tokens": out, "cache_creation_input_tokens": 90, "cache_read_input_tokens": 5000}},
    }


def reader_for(root: Path) -> UsageReader:
    claude = next(s for s in SOURCES if s.id == "claude")
    return UsageReader([Source(claude.id, claude.name, lambda: [root], ".jsonl", event=claude_event)])


def test_claude_usage_windows_and_cache_reads(tmp_path):
    f = tmp_path / "proj" / "s.jsonl"
    write(f, [claude_line(1, 100), claude_line(2, 200, offset=10 * 3600), claude_line(3, 300, offset=3 * 86400)])
    (a,) = reader_for(tmp_path).read()
    assert a.detected
    assert a.tokens_5h == 200  # 10 + 100 + 90, cache reads are not counted
    assert a.tokens_24h == 200 + 300
    assert a.tokens_7d == 200 + 300 + 400


def test_incremental_read_and_dedupe(tmp_path):
    f = tmp_path / "s.jsonl"
    write(f, [claude_line(1, 100)])
    r = reader_for(tmp_path)
    assert r.read()[0].tokens_5h == 200
    with f.open("a") as fh:
        fh.write(json.dumps(claude_line(1, 100)) + "\n")  # same message again
        fh.write(json.dumps(claude_line(2, 100)) + "\n")
        fh.write('{"partial": ')  # unfinished line must wait for its newline
    assert r.read()[0].tokens_5h == 400


def test_bad_lines_are_ignored(tmp_path):
    (tmp_path / "s.jsonl").write_text("not json\n[1,2]\n" + json.dumps(claude_line(1, 5)) + "\n")
    assert reader_for(tmp_path).read()[0].tokens_5h == 105


def test_missing_agent_is_not_detected(tmp_path):
    (a,) = reader_for(tmp_path / "nope").read()
    assert not a.detected and a.tokens_7d == 0


def test_codex_tokens_and_limits():
    obj = {
        "timestamp": iso(),
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {"last_token_usage": {"input_tokens": 1000, "output_tokens": 50}},
            "rate_limits": {
                "primary": {"used_percent": 42.0, "window_minutes": 300, "resets_in_seconds": 600},
                "secondary": {"used_percent": 7, "window_minutes": 10080, "resets_in_seconds": 86400},
            },
        },
    }
    assert codex_event(obj)[1] == 1050
    labels = [(lim.label, lim.used_percent) for lim in codex_limits(obj, time.time())]
    assert labels == [("5h", 42.0), ("7d", 7.0)]


def test_panel_renders_without_data():
    p = AgentsPanel()
    data = p.collect()
    assert p.render(data, 80, 12) is not None
    assert isinstance(p.summary(data), str)
    assert short(950) == "950" and short(12300) == "12.3k" and short(4_500_000) == "4.5M"


def test_idle_agent_reports_what_it_scanned(tmp_path):
    (tmp_path / "old.jsonl").write_text(json.dumps(claude_line(1, 5, offset=30 * 86400)) + "\n")
    import os

    old = time.time() - 30 * 86400
    os.utime(tmp_path / "old.jsonl", (old, old))
    (a,) = reader_for(tmp_path).read()
    assert a.detected and a.files == 0 and a.tokens_7d == 0 and a.where


def test_timestamp_forms():
    from deskwatch.panels._agent_sources import parse_ts

    base = parse_ts("2026-01-02T03:04:05Z")
    assert parse_ts("2026-01-02T03:04:05.5Z") == base + 0.5
    assert parse_ts("2026-01-02T03:04:05.123456789Z") is not None
    assert parse_ts("2026-01-02T03:04:05.123+00:00") is not None
    assert parse_ts("garbage") is None


def test_streamed_message_counts_once_with_its_largest_usage(tmp_path):
    def line(out):
        d = claude_line(1, out)
        d["message"]["usage"]["cache_creation_input_tokens"] = 0
        d["message"]["usage"]["input_tokens"] = 0
        return d

    f = tmp_path / "s.jsonl"
    write(f, [line(5), line(5), line(120)])  # partial, repeat, final
    r = reader_for(tmp_path)
    assert r.read()[0].tokens_5h == 120
    with f.open("a") as fh:
        fh.write(json.dumps(line(120)) + "\n")
    assert r.read()[0].tokens_5h == 120


def test_limit_bars_of_one_agent_line_up():
    from rich.console import Console

    from deskwatch.panels._agent_sources import AgentUsage, Limit

    now = time.time()
    agent = AgentUsage(id="codex", name="Codex CLI", where="~/.codex", detected=True)
    agent.tokens_5h = agent.tokens_24h = agent.tokens_7d = 1000
    agent.limits = [Limit("5h", 82.0, now + 3 * 3600), Limit("7d", 5.0, now + 3 * 86400 + 23 * 3600)]
    console = Console(width=58, no_color=True)
    with console.capture() as cap:
        console.print(AgentsPanel().render([agent], 56, 20))
    bars = [line for line in cap.get().splitlines() if "░" in line or "█" in line]
    assert len(bars) == 2
    assert len({line.find("%") for line in bars}) == 1  # same bar width, so the percents line up


def test_a_short_panel_keeps_the_limit_that_warns_in_view():
    from rich.console import Console

    from deskwatch.panels._agent_sources import AgentUsage, Limit

    now = time.time()
    calm = AgentUsage("claude", "Claude Code", True, tokens_5h=5, tokens_24h=5, tokens_7d=5, limits_note="agents.plan_limit")
    close = AgentUsage("codex", "Codex CLI", True, tokens_5h=5, tokens_24h=5, tokens_7d=5,
                       limits=[Limit("5h", 91.0, now + 3600)])
    console = Console(width=60, no_color=True)
    with console.capture() as cap:
        console.print(AgentsPanel().render([calm, close], 58, 4))
    lines = cap.get().splitlines()[:4]  # the frame shows only the first rows
    assert any("91%" in line for line in lines)
    with console.capture() as cap:
        console.print(AgentsPanel().render([calm, close], 58, 30))
    assert cap.get().index("Claude Code") < cap.get().index("Codex CLI")  # with room, the order stays


def test_only_regular_files_are_read_and_the_file_cap_holds(tmp_path):
    import os

    import pytest

    from deskwatch.panels._agent_sources import find_files

    if not hasattr(os, "mkfifo"):
        pytest.skip("no named pipes on this system")
    for i in range(5):
        (tmp_path / f"s{i}.jsonl").write_text("{}\n")
    os.mkfifo(tmp_path / "pipe.jsonl")
    (tmp_path / "link.jsonl").symlink_to(tmp_path / "s0.jsonl")
    names = {p.name for p, _ in find_files([tmp_path], ".jsonl", 0)}
    assert names == {f"s{i}.jsonl" for i in range(5)}
    assert len(find_files([tmp_path], ".jsonl", 0, limit=2)) == 2


def test_a_cycle_reads_at_most_its_budget_and_the_rest_comes_next(tmp_path, monkeypatch):
    from deskwatch.panels import _agent_sources

    lines = [claude_line(i, 100) for i in range(4000)]
    write(tmp_path / "big.jsonl", lines)
    size = (tmp_path / "big.jsonl").stat().st_size
    monkeypatch.setattr(_agent_sources, "MAX_CYCLE_READ", size // 3)
    r = reader_for(tmp_path)
    first = r.read()[0].tokens_7d
    assert 0 < first < 4000 * 200
    for _ in range(10):
        total = r.read()[0].tokens_7d
    assert total == 4000 * 200


def test_windows_are_exact_to_the_minute_and_future_events_are_not_counted(tmp_path):
    # each line is 100 + 10 + 90 = 200 tokens
    write(tmp_path / "s.jsonl", [
        claude_line(1, 0, offset=5 * 3600 + 40 * 60),  # 5h40m ago: outside 5h (the old hour buckets counted it)
        claude_line(2, 0, offset=4 * 3600 + 50 * 60),  # inside 5h
        claude_line(3, 0, offset=24 * 3600 + 40 * 60),  # outside 24h
        claude_line(4, 0, offset=-2 * 3600),  # stamped two hours in the future: a wrong clock
    ])
    (a,) = reader_for(tmp_path).read()
    assert a.tokens_5h == 100
    assert a.tokens_24h == 200
    assert a.tokens_7d == 300


def test_a_timestamp_that_cannot_be_used_does_not_stop_the_file(tmp_path):
    bad = claude_line(1, 100)
    bad["timestamp"] = 1e400  # infinity after json parsing
    write(tmp_path / "s.jsonl", [bad, claude_line(2, 100)])
    assert reader_for(tmp_path).read()[0].tokens_5h == 200


def test_codex_reset_counts_from_the_event_and_repeated_events_count_once(tmp_path):
    def event(offset, total):
        return {
            "timestamp": iso(offset),
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {"last_token_usage": {"input_tokens": 90, "output_tokens": 10},
                         "total_token_usage": {"total_tokens": total}},
                "rate_limits": {"primary": {"used_percent": 50, "window_minutes": 300, "resets_in_seconds": 3 * 3600}},
            },
        }

    now = time.time()
    (lim,) = codex_limits(event(2 * 3600, 100), now)
    assert abs(lim.resets_at - (now + 3600)) < 5  # written 2h ago with 3h to go: 1h left
    write(tmp_path / "s.jsonl", [event(60, 100), event(60, 100), event(30, 200)])
    reader = UsageReader([Source("codex", "Codex CLI", lambda: [tmp_path], ".jsonl", event=codex_event)])
    assert reader.read()[0].tokens_5h == 200  # the repeated first event is counted once


def test_old_message_keys_are_forgotten(tmp_path, monkeypatch):
    from deskwatch.panels import _agent_sources

    write(tmp_path / "s.jsonl", [claude_line(i, 1, offset=8 * 86400) for i in range(50)]
          + [claude_line(100 + i, 1) for i in range(30)])
    r = reader_for(tmp_path)
    r.read()
    (state,) = r._state.values()
    assert len(state.seen) == 30  # the keys from 8 days ago are gone
    monkeypatch.setattr(_agent_sources, "MAX_SEEN", 10)
    r.read()
    assert len(state.seen) == 10


def test_a_rotated_log_keeps_nothing_from_the_old_file(tmp_path):
    from deskwatch.panels._agent_sources import FileState, Limit

    f = tmp_path / "s.jsonl"
    write(f, [claude_line(1, 100)])
    r = reader_for(tmp_path)
    r.read()
    (state,) = r._state.values()
    state.limits, state.limits_at, state.last_event = [Limit("5h", 99.0)], 1.0, time.time()
    state.inode = -1  # as if the file had been replaced
    f.write_text("")
    r.read()
    assert isinstance(state, FileState) and state.limits == [] and state.last_event == 0.0


def test_a_line_the_parser_trips_on_does_not_cost_the_lines_after_it(tmp_path):
    def picky(obj):
        if obj.get("boom"):
            raise TypeError("odd shape")
        return claude_event(obj)

    write(tmp_path / "s.jsonl", [claude_line(1, 100), {"boom": 1}, claude_line(2, 100)])
    reader = UsageReader([Source("claude", "Claude Code", lambda: [tmp_path], ".jsonl", event=picky)])
    assert reader.read()[0].tokens_5h == 400


def test_a_gemini_file_caught_mid_write_keeps_the_last_good_numbers(tmp_path):
    import os

    gemini = next(s for s in SOURCES if s.id == "gemini")
    reader = UsageReader([Source("gemini", "Gemini CLI", lambda: [tmp_path], ".json", whole_file_json=gemini.whole_file_json)])
    f = tmp_path / "chat.json"
    f.write_text(json.dumps({"messages": [{"type": "gemini", "timestamp": iso(60), "tokens": {"total": 500}}]}))
    assert reader.read()[0].tokens_5h == 500
    f.write_text('{"messages": [{"type": "gemini", "tok')  # half written
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert reader.read()[0].tokens_5h == 500
    f.write_text(json.dumps({"messages": [{"type": "gemini", "timestamp": iso(60), "tokens": {"total": 700}}]}))
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))
    assert reader.read()[0].tokens_5h == 700  # a failed parse did not mark the file as read


def test_agents_and_today_share_one_read_of_the_logs():
    from deskwatch.panels._agent_sources import SharedReader
    from deskwatch.panels.agents import AgentsPanel as Agents
    from deskwatch.panels.today import TodayPanel

    assert Agents()._reader is TodayPanel()._reader
    shared = SharedReader()
    calls = []
    shared._reader = type("R", (), {"read": lambda self: calls.append(1) or []})()
    shared.read(max_age=60)
    shared.read(max_age=60)
    assert len(calls) == 1
    shared.read(max_age=0)
    assert len(calls) == 2
