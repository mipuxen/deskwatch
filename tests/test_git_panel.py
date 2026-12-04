"""Tests for the git repos panel (real git, temporary folders)."""

import shutil
import subprocess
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
    before = sorted((p.name, p.stat().st_mtime_ns) for p in (repo / ".git").iterdir())
    read_repo(repo)
    after = sorted((p.name, p.stat().st_mtime_ns) for p in (repo / ".git").iterdir())
    assert before == after  # not even the index is rewritten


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
    console = Console(width=80, record=True, file=open("/dev/null", "w"))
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
    c = Console(width=80, record=True, file=open("/dev/null", "w"))
    c.print(panel.render(GitData([evil], "~"), 78, 6))
    assert "\x1b" not in c.export_text()
