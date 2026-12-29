"""Tests for the git repos panel (real git, temporary folders)."""

import io
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from deskwatch.panels import git as gitmod
from deskwatch.panels.git import GitPanel, RepoInfo, ago, find_repos, parse_status, read_repo

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def run(path, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(path), *args],
        check=True, capture_output=True,
    )


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    run(path, "init", "-q", "-b", "main")
    # Recent git starts background maintenance after a commit. It can finish later and leave
    # .git/objects/maintenance.lock behind, which would look like the panel wrote into the repo.
    run(path, "config", "maintenance.auto", "false")
    run(path, "config", "gc.auto", "0")
    (path / "a.txt").write_text("one")
    run(path, "add", "a.txt")
    run(path, "commit", "-q", "-m", "first commit")
    return path


def test_parse_status_counts_everything():
    info = RepoInfo("x", "/x")
    parse_status(
        "# branch.oid abc\n# branch.head feature\n# branch.upstream origin/feature\n# branch.ab +2 -1\n"
        "1 .M N... 100644 100644 100644 a b a.txt\n1 M. N... 100644 100644 100644 a b b.txt\n"
        "u UU N... 1 2 3 4 a b c.txt\n? new.txt\n? other.txt\n",
        info,
    )
    assert (info.branch, info.ahead, info.behind) == ("feature", 2, 1)
    assert (info.changed, info.untracked, info.conflicts) == (2, 2, 1)
    assert info.dirty


def test_parse_status_detached_head():
    info = RepoInfo("x", "/x")
    parse_status("# branch.head (detached)\n", info)
    assert info.detached and info.branch == "detached" and not info.dirty


def test_ago():
    assert ago(1000, 1030) == "now"
    assert ago(0, 90) == "1m"
    assert ago(0, 3 * 3600) == "3h"
    assert ago(0, 2 * 86400) == "2d"
    assert ago(0, 15 * 86400) == "2w"


@needs_git
def test_read_repo_clean_then_dirty(tmp_path):
    repo = make_repo(tmp_path / "proj")
    info = read_repo(repo)
    assert info.error is None and info.branch == "main" and not info.dirty
    assert info.subject == "first commit" and info.last_commit
    (repo / "a.txt").write_text("two")
    (repo / "new.txt").write_text("x")
    info = read_repo(repo)
    assert info.changed == 1 and info.untracked == 1 and info.dirty


@needs_git
def test_reading_a_repo_does_not_change_it(tmp_path):
    repo = make_repo(tmp_path / "proj")
    (repo / "a.txt").write_text("two")

    def snapshot():
        # Files only: some systems touch the modified time of a folder (such as .git/objects) on a plain read.
        return sorted(
            (str(p.relative_to(repo)), p.stat().st_size, p.stat().st_mtime_ns)
            for p in (repo / ".git").rglob("*")
            if p.is_file()
        )

    before = snapshot()
    read_repo(repo)
    assert snapshot() == before  # no new files, and not even the index is rewritten


@needs_git
def test_find_repos_depth_and_symlinks(tmp_path):
    make_repo(tmp_path / "code" / "one")
    make_repo(tmp_path / "code" / "group" / "two")
    (tmp_path / "code" / "plain").mkdir()
    link = tmp_path / "code" / "link"
    link.symlink_to(tmp_path / "code" / "one")
    names = sorted(p.name for p in find_repos([tmp_path / "code"]))
    assert names == ["one", "two"]  # the symlink is not followed, the plain folder is skipped


def test_find_repos_is_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(gitmod, "MAX_REPOS", 3)
    for i in range(6):
        (tmp_path / f"r{i}" / ".git").mkdir(parents=True)
    assert len(find_repos([tmp_path])) == 3


def test_env_override_of_roots(monkeypatch, tmp_path):
    assert gitmod.default_roots({"DESKWATCH_REPOS": f"{tmp_path}"}) == [tmp_path]


@needs_git
def test_panel_collects_and_renders(tmp_path, monkeypatch):
    make_repo(tmp_path / "code" / "proj")
    monkeypatch.setenv("DESKWATCH_REPOS", str(tmp_path / "code"))
    panel = GitPanel()
    data = panel.collect()
    assert [r.name for r in data.repos] == ["proj"]
    from rich.console import Console
    console = Console(width=80, record=True, file=io.StringIO())
    console.print(panel.render(data, 70, 10))
    out = console.export_text()
    assert "proj" in out and "main" in out and "first commit" in out
    assert "1" in panel.status(data).plain and "clean" in out


def test_panel_handles_no_repos_and_hostile_names(tmp_path):
    from rich.console import Console
    panel = GitPanel()
    panel._roots = [tmp_path]
    data = panel.collect()
    assert data.repos == []
    assert "no git" in str(panel.render(data, 60, 5))
    evil = RepoInfo("na\x1b[31mme", "/x", branch="b\x1br", subject="s\x1b]0;x\x07")
    from deskwatch.panels.git import GitData
    c = Console(width=80, record=True, file=io.StringIO())
    c.print(panel.render(GitData([evil], "~"), 78, 6))
    assert "\x1b" not in c.export_text()


def test_protected_folders_are_never_opened(tmp_path, monkeypatch):
    # A home-like folder: repos in Documents or Desktop must not be found, and the
    # folders must not even be looked into (that is what triggers the macOS prompt).
    for name in ("Documents", "Desktop", "Downloads", "Library"):
        (tmp_path / name / "proj" / ".git").mkdir(parents=True)
    (tmp_path / "code" / "ok" / ".git").mkdir(parents=True)
    opened = []
    real = Path.iterdir

    def spy(self):
        opened.append(self.name)
        return real(self)

    monkeypatch.setattr(Path, "iterdir", spy)
    found = [p.name for p in find_repos([tmp_path])]
    assert found == ["ok"]
    assert not {"Documents", "Desktop", "Downloads", "Library"} & set(opened)


def test_explicit_folder_is_allowed_even_in_a_protected_place(tmp_path):
    root = tmp_path / "Documents" / "code"
    (root / "mine" / ".git").mkdir(parents=True)
    assert [p.name for p in find_repos([root])] == ["mine"]


def test_config_file_and_priority(tmp_path):
    cfg = tmp_path / "deskwatch" / "repos"
    cfg.parent.mkdir()
    cfg.write_text("# my code\n~/work/a\n\n/srv/b  # server\n")
    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    assert gitmod.default_roots(env) == [Path("~/work/a").expanduser(), Path("/srv/b")]
    env["DESKWATCH_REPOS"] = "/x"  # the option or variable wins over the file
    assert gitmod.default_roots(env) == [Path("/x")]


def test_git_path_option_sets_the_search_folders(monkeypatch, tmp_path):
    from deskwatch import app

    monkeypatch.delenv("DESKWATCH_REPOS", raising=False)
    monkeypatch.setattr("sys.argv", ["deskwatch"])
    app.main(["--git-path", str(tmp_path), "--panels", "git", "--once"])
    import os
    assert os.environ["DESKWATCH_REPOS"] == str(tmp_path)
    monkeypatch.delenv("DESKWATCH_REPOS")


@needs_git
def test_a_slow_repo_cannot_hold_up_the_panel(tmp_path, monkeypatch):
    for i in range(4):
        make_repo(tmp_path / "code" / f"r{i}")
    monkeypatch.setenv("DESKWATCH_REPOS", str(tmp_path / "code"))
    monkeypatch.setattr(gitmod, "READ_BUDGET", 0.0)  # budget used up at once
    panel = GitPanel()
    first = panel.collect()
    assert len(first.repos) <= 1  # at most the repo read before the deadline check
    monkeypatch.setattr(gitmod, "READ_BUDGET", 30.0)
    for _ in range(5):  # a few refreshes read everything, oldest first
        data = panel.collect()
    assert len(data.repos) == 4


def test_changes_and_age_fit_in_a_narrow_panel():
    import time

    from rich.console import Console

    now = time.time()
    repo = RepoInfo("api-gateway", "/x", branch="fix/timeouts-and-retries", ahead=1, changed=2, conflicts=1,
                    last_commit=now - 3 * 86400)
    data = gitmod.GitData(repos=[repo], where="~/code")
    console = Console(width=56, no_color=True)
    with console.capture() as cap:
        console.print(GitPanel().render(data, 56, 4))
    line = cap.get().splitlines()[0]
    assert line.rstrip().endswith("3d") and "1 conflict 2 changed" in line
    assert "fix/" in line and "…" in line  # the branch is cut, with an ellipsis


@needs_git
def test_a_filter_in_the_repo_config_never_runs(tmp_path):
    repo = make_repo(tmp_path / "r")
    marker = tmp_path / "filter-ran"
    run(repo, "config", "filter.evil.clean", f"sh -c 'touch {marker}; cat'")
    (repo / ".gitattributes").write_text("*.txt filter=evil\n")
    (repo / ".git" / "info").mkdir(exist_ok=True)
    (repo / ".git" / "info" / "attributes").write_text("* filter=evil\n")
    time.sleep(1.1)
    (repo / "a.txt").write_text("one")  # same size, newer time: git compares the content
    info = read_repo(repo)
    assert not marker.exists() and info.error is None


def test_a_git_command_never_waits_longer_than_the_refresh_has_left():
    from deskwatch.panels.git import GIT_TIMEOUT, time_left

    now = time.monotonic()
    assert time_left(now + 60) == GIT_TIMEOUT
    assert 1.0 < time_left(now + 1.5) <= 1.5
    assert time_left(now - 5) == 0.5


def test_the_repos_file_is_read_only_up_to_its_limit_and_never_as_a_pipe(tmp_path):
    import os

    from deskwatch.panels import git as gp

    big = tmp_path / "repos"
    big.write_text(str(tmp_path) + "\n" + "#" * 100_000)
    assert len(gp._read_head(big, gp.MAX_CONFIG_BYTES)) == gp.MAX_CONFIG_BYTES
    if hasattr(os, "mkfifo"):
        fifo = tmp_path / "fifo"
        os.mkfifo(fifo)
        with pytest.raises(OSError):
            gp._read_head(fifo, 10)
