"""Tests for limit warnings, the processes, today and GitHub panels."""

import io
import json
import subprocess
import time
import urllib.error

import pytest
from rich.console import Console

from deskwatch import i18n, limits
from deskwatch.layout import DashState, compose, frame
from deskwatch.panel import PanelWorker
from deskwatch.panels import github
from deskwatch.panels._agent_sources import AgentUsage, Limit, local_midnight
from deskwatch.panels._procs import ProcInfo, ProcSampler, parse_proc_stat, parse_ps, short_bytes
from deskwatch.panels.agents import AgentsPanel, add_budgets, near_limits
from deskwatch.panels.processes import pick_top
from deskwatch.panels.today import commits_today

# --- limits --------------------------------------------------------------------------


def test_warn_threshold_default_and_env():
    assert limits.warn_at({}) == 80
    assert limits.warn_at({"DESKWATCH_LIMIT_WARN": "70"}) == 70
    for bad in ("abc", "0", "99", "-5"):
        assert limits.warn_at({"DESKWATCH_LIMIT_WARN": bad}) == 80
    assert limits.level(79.9, 80) is None
    assert limits.level(80, 80) == limits.WARN
    assert limits.level(95, 80) == limits.BAD
    assert limits.worst([None, "warn", None]) == "warn"
    assert limits.worst(["warn", "bad"]) == "bad"
    assert limits.worst([]) is None


def test_amounts_and_budgets():
    assert limits.parse_amount("2M") == 2_000_000
    assert limits.parse_amount("500k") == 500_000
    assert limits.parse_amount("1.5m") == 1_500_000
    assert limits.parse_amount("12") == 12
    assert limits.parse_amount("lots") == 0
    env = {"DESKWATCH_CLAUDE_BUDGET_5H": "1M", "DESKWATCH_CLAUDE_BUDGET_24H": "junk"}
    assert limits.budgets("claude", env) == {"5h": 1_000_000}


def test_budget_becomes_a_limit_only_without_a_real_one():
    env = {"DESKWATCH_CLAUDE_BUDGET_5H": "1M", "DESKWATCH_CODEX_BUDGET_5H": "1M"}
    claude = AgentUsage("claude", "Claude Code", True, tokens_5h=850_000)
    codex = AgentUsage("codex", "Codex CLI", True, tokens_5h=10, limits=[Limit("5h", 30.0)])
    add_budgets([claude, codex], env)
    assert len(claude.limits) == 1 and claude.limits[0].budget
    assert claude.limits[0].used_percent == pytest.approx(85.0)
    assert [x.used_percent for x in codex.limits] == [30.0]  # the agent's own limit wins


def test_agents_alert_and_summary_row_warning(monkeypatch):
    monkeypatch.delenv("DESKWATCH_LIMIT_WARN", raising=False)
    panel = AgentsPanel.__new__(AgentsPanel)
    calm = [AgentUsage("codex", "Codex CLI", True, tokens_24h=5, limits=[Limit("5h", 40.0)])]
    close = [AgentUsage("codex", "Codex CLI", True, tokens_24h=5, limits=[Limit("5h", 84.0)])]
    full = [AgentUsage("codex", "Codex CLI", True, tokens_24h=5, limits=[Limit("5h", 97.0)])]
    assert panel.alert(calm) is None
    assert panel.alert(close) == "warn"
    assert panel.alert(full) == "bad"
    assert near_limits(calm) == []
    assert "⚠ Codex 5h 84%" in panel.brief(close).plain


def test_frame_shows_the_alert():
    lines, _ = frame("AI agents", [], 40, 4, collapsed=False, enlarged=False, selected=False, alert="warn")
    top = "".join(s.text for s in lines[0])
    assert "⚠ AI agents" in top
    assert lines[0][0].style.color.name == "#ffd75f"
    lines, _ = frame("AI agents", [], 40, 4, collapsed=False, enlarged=False, selected=False)
    assert "⚠" not in "".join(s.text for s in lines[0])


def test_a_panel_that_raises_in_alert_does_not_break_the_screen():
    class Broken(AgentsPanel):
        def __init__(self):
            pass

        def collect(self):
            return []

        def alert(self, data):
            raise RuntimeError("boom")

    w = PanelWorker(Broken())
    w.collect_once()
    console = Console(width=80, height=20, file=io.StringIO())
    compose(DashState(order=["agents"]), {"agents": w}, console, 80, 20)


# --- processes -----------------------------------------------------------------------


def test_parse_proc_stat_with_odd_names():
    line = "1234 (my (odd) name) S 1 2 3 4 5 6 7 8 9 10 150 50 0 0 20 0 4 0 100 1000 2500 rest"
    assert parse_proc_stat(line) == ("my (odd) name", 200, 2500, 100)
    assert parse_proc_stat("garbage") is None
    assert parse_proc_stat("1 (x) S 1 2") is None


def test_parse_ps():
    text = "  10  12.5  2048 /usr/bin/node\n 11 0,3 100 Google Chrome Helper\nbad line\n"
    procs = parse_ps(text)
    assert procs[0] == ProcInfo(10, "node", 12.5, 2048 * 1024)
    assert procs[1].name == "Google Chrome Helper" and procs[1].cpu == pytest.approx(0.3)
    assert len(procs) == 2


def test_pick_top_and_sizes():
    procs = [ProcInfo(1, "a", 5, 10), ProcInfo(2, "b", 50, 20), ProcInfo(3, "big", 0, 9 << 30)]
    data = pick_top(procs, n=2)
    assert [p.name for p in data.top] == ["b", "a"]
    assert data.biggest.name == "big" and data.count == 3
    assert pick_top([]).top == []
    assert short_bytes(1536 << 20) == "1.5G" and short_bytes(200 << 20) == "200M"


def test_sampler_reads_this_process():
    import os

    sampler = ProcSampler()
    sampler.sample([os.getpid()])
    (me,) = sampler.sample([os.getpid()])
    assert me.pid == os.getpid() and me.rss > 0 and me.cpu >= 0
    assert sampler.sample([]) == []


# --- today ---------------------------------------------------------------------------


def _git(repo, *args, **env):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env={**_base_env(), **env})


def _base_env():
    import os

    return {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "GIT_CONFIG_NOSYSTEM": "1"}


def test_commits_today_counts_only_mine_and_only_today(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "me@example.com")
    _git(repo, "config", "user.name", "Me")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "mine today")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "old", GIT_AUTHOR_DATE="2020-01-01T00:00:00")
    _git(repo, "-c", "user.email=someone@else.com", "commit", "-q", "--allow-empty", "-m", "theirs")
    assert commits_today(repo, local_midnight(time.time()) - 60) == 1


def test_without_a_git_email_no_commits_are_counted(tmp_path, monkeypatch):
    from deskwatch.panels.today import TodayData, TodayPanel

    monkeypatch.setenv("HOME", str(tmp_path))  # no global git config either
    repo = tmp_path / "r"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "-c", "user.email=someone@else.com", "-c", "user.name=X", "commit", "-q", "--allow-empty", "-m", "theirs")
    assert commits_today(repo, local_midnight(time.time()) - 60) is None
    out = TodayPanel().render(TodayData(no_email=1), 120, 1)
    assert "user.email" in "".join(r.plain for r in out.renderables)


def test_today_reads_repos_in_turns_and_starts_over_at_midnight(tmp_path, monkeypatch):
    from deskwatch.panels import today

    paths = [tmp_path / f"r{i}" for i in range(4)]
    seen = []

    def fake(path, since, deadline=None):
        seen.append(path)
        return 1

    monkeypatch.setattr(today, "commits_today", fake)
    monkeypatch.setattr(today, "find_repos", lambda roots: paths)
    monkeypatch.setattr(today.shutil, "which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(today, "READ_BUDGET", -1.0)  # time for one repo per refresh
    panel = today.TodayPanel()
    panel._reader = type("R", (), {"read": lambda self, max_age=0: []})()
    for _ in range(4):
        panel.collect()
    assert seen == paths  # every repo had its turn
    assert panel.collect().commits == 4
    monkeypatch.setattr(today, "local_midnight", lambda now: now + 1)  # the day changed
    assert panel.collect().commits == 1  # only the repo read since midnight counts


def test_local_midnight_is_today():
    now = time.time()
    m = local_midnight(now)
    assert 0 <= now - m < 86400 + 3600
    assert time.localtime(m)[:3] == time.localtime(now)[:3]


# --- GitHub --------------------------------------------------------------------------


def test_github_is_off_by_default(monkeypatch):
    monkeypatch.delenv("DESKWATCH_GITHUB", raising=False)
    panel = github.GitHubPanel()
    data = panel.collect()
    assert data.state == "off"
    assert panel.brief(data).plain == ""  # stays out of the summary row
    assert github.enabled({"DESKWATCH_GITHUB": "1"})


def test_token_shape_is_checked():
    good = "ghp_" + "a" * 36
    assert github.clean_token(good + "\n") == good
    assert github.clean_token("abc") is None
    assert github.clean_token("ghp_aaaaaaaaaaaaaaaaaaaaaaa\r\nX-Evil: 1") is None
    assert github.find_token({"GH_TOKEN": "bad token", "GITHUB_TOKEN": good, "PATH": ""}) == good


SAMPLE = {
    "viewer": {
        "login": "me",
        "pullRequests": {
            "totalCount": 3,
            "nodes": [
                {"number": 5, "title": "Fix\x1b[31m it", "isDraft": False, "repository": {"nameWithOwner": "me/a"},
                 "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE"}}}]}},
                {"number": 6, "title": "Draft", "isDraft": True, "repository": {"nameWithOwner": "me/a"},
                 "commits": {"nodes": [{"commit": {"statusCheckRollup": None}}]}},
                {"number": "x"},
                "junk",
            ],
        },
    },
    "search": {"issueCount": 1, "nodes": [{"number": 9, "title": "Review me", "repository": {"nameWithOwner": "t/b"},
                                            "author": {"login": "sam"}}, {}]},
}


def test_parse_is_strict_and_strips_control_characters():
    data = github.parse(SAMPLE)
    assert data.login == "me" and data.mine_total == 3 and data.reviews_total == 1
    assert [p.number for p in data.mine] == [5, 6]
    assert data.mine[0].title == "Fix[31m it" and data.mine[0].ci == "failure"
    assert data.mine[1].ci == "" and data.mine[1].draft
    assert data.reviews[0].author == "sam"
    assert github.parse({}).mine == []
    panel = github.GitHubPanel()
    assert panel.alert(data) == "bad"
    assert "1 failing" in panel.brief(data).plain


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    def __init__(self, result):
        self.result = result
        self.requests = []

    def open(self, req, timeout):
        self.requests.append(req)
        if isinstance(self.result, Exception):
            raise self.result
        return FakeResponse(self.result)


def test_query_sends_only_the_fixed_read_only_query_to_github():
    token = "ghp_" + "b" * 36
    opener = FakeOpener(json.dumps({"data": SAMPLE}).encode())
    assert github.query(token, opener)["viewer"]["login"] == "me"
    (req,) = opener.requests
    assert req.full_url == "https://api.github.com/graphql"
    body = json.loads(req.data)
    assert body == {"query": github.QUERY}
    assert "mutation" not in github.QUERY


@pytest.mark.parametrize("error, state", [
    (urllib.error.HTTPError(github.API_URL, 401, "no", {}, None), "bad_token"),
    (urllib.error.HTTPError(github.API_URL, 403, "no", {"x-ratelimit-remaining": "0"}, None), "rate_limited"),
    (urllib.error.HTTPError(github.API_URL, 403, "no", {}, None), "no_access"),
    (urllib.error.HTTPError(github.API_URL, 429, "slow", {}, None), "rate_limited"),
    (urllib.error.HTTPError(github.API_URL, 302, "moved", {}, None), "error"),
    (urllib.error.URLError("down"), "offline"),
    (TimeoutError(), "offline"),
], ids=["401", "403-limit", "403-access", "429", "302", "down", "timeout"])
def test_errors_become_fixed_states_without_the_token(error, state):
    token = "ghp_" + "c" * 36
    with pytest.raises(github.ApiError) as info:
        github.query(token, FakeOpener(error))
    assert str(info.value) == state
    assert token not in repr(info.value) and info.value.__cause__ is None


def test_oversized_or_odd_answers_are_refused():
    token = "ghp_" + "d" * 36
    for body in (b"x" * (github.MAX_RESPONSE + 10), b"not json", b"[]", b'{"errors": []}'):
        with pytest.raises(github.ApiError):
            github.query(token, FakeOpener(body))


def test_a_partial_answer_with_errors_is_not_used():
    token = "ghp_" + "d" * 36
    partial = {"data": {"viewer": None, "search": None}, "errors": [{"message": "x"}]}
    with pytest.raises(github.ApiError, match="^error$"):
        github.query(token, FakeOpener(json.dumps(partial).encode()))
    limited = {"data": {}, "errors": [{"type": "RATE_LIMITED", "message": "slow down"}]}
    with pytest.raises(github.ApiError, match="^rate_limited$"):
        github.query(token, FakeOpener(json.dumps(limited).encode()))


def test_redirects_are_refused():
    handler = github._NoRedirect()
    assert handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example/") is None


def test_panel_keeps_last_answer_when_offline(monkeypatch):
    monkeypatch.setenv("DESKWATCH_GITHUB", "1")
    panel = github.GitHubPanel()
    panel._token = "ghp_" + "e" * 36
    monkeypatch.setattr(github, "query", lambda token: SAMPLE)
    assert panel.collect().state == "ok"

    def down(token):
        raise github.ApiError("offline")

    monkeypatch.setattr(github, "query", down)
    data = panel.collect()
    assert data.state == "offline" and data.mine_total == 3

    def rejected(token):
        raise github.ApiError("bad_token")

    monkeypatch.setattr(github, "query", rejected)
    assert panel.collect().state == "bad_token" and panel._token is None


def test_every_github_state_has_texts():
    keys = set(i18n.keys())
    for state in ("off", "no_token", "bad_token", "no_access", "rate_limited", "offline", "error"):
        assert f"github.{state}" in keys
        if state != "off":
            assert f"github.{state}_short" in keys


def test_local_midnight_on_a_summer_time_day():
    import os

    if not hasattr(time, "tzset"):
        pytest.skip("no tzset on this platform")
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Berlin"
    time.tzset()
    try:
        # 2026-03-29: clocks go from 02:00 to 03:00. At 12:00 local, midnight was 11 hours ago, not 12.
        noon = time.mktime((2026, 3, 29, 12, 0, 0, 0, 0, -1))
        m = local_midnight(noon)
        assert time.localtime(m)[:6] == (2026, 3, 29, 0, 0, 0)
        assert noon - m == 11 * 3600
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time.tzset()


def test_a_reused_pid_does_not_inherit_the_old_process_cpu(monkeypatch):
    from deskwatch.panels import _procs

    stat = {"text": ""}

    class FakePath:
        def __init__(self, p):
            pass

        def read_text(self, errors=None):
            return stat["text"]

    def line(ticks, start):
        return f"7 (p) S 1 2 3 4 5 6 7 8 9 10 {ticks} 0 0 0 20 0 1 0 {start} 1000 10 rest"

    monkeypatch.setattr(_procs, "Path", FakePath)
    sampler = ProcSampler()
    stat["text"] = line(100, 5)
    sampler._proc({7})
    sampler._prev_at -= 1.0  # one second later
    stat["text"] = line(50_000, 999)  # same pid, a new process that has used a lot of CPU in its life
    (info,) = sampler._proc({7})
    assert info.cpu == 0.0


def test_a_huge_budget_is_ignored_instead_of_crashing():
    from deskwatch.limits import budgets, parse_amount

    assert parse_amount("9" * 400) == 0
    assert parse_amount("2M") == 2_000_000
    assert budgets("claude", {"DESKWATCH_CLAUDE_BUDGET_5H": "9" * 400}) == {}
