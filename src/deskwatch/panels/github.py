"""GitHub panel: your open pull requests, reviews waiting for you, and CI.

This is the only panel that talks to the network, so it is OFF until you
turn it on with `--github` (or DESKWATCH_GITHUB=1). When it is on:

- it sends one read-only query to https://api.github.com/graphql every few
  minutes, and nothing else; no other host is ever contacted, redirects
  are refused, and nothing on GitHub is ever changed
- the token comes from GH_TOKEN / GITHUB_TOKEN, or from `gh auth token`
  (the GitHub CLI you are already signed in to); it is kept in memory only,
  never written to disk, never shown, and never put in an error message
- everything GitHub sends back is treated as untrusted text: its size is
  capped and control characters are removed before it is drawn
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from rich.console import Group, RenderableType
from rich.text import Text

from deskwatch import theme
from deskwatch.i18n import t
from deskwatch.panel import Panel, sanitize

API_URL = "https://api.github.com/graphql"
TIMEOUT = 10.0
MAX_RESPONSE = 1024 * 1024  # bytes
MAX_ITEMS = 10  # PRs fetched per list; CI status and the failing count only cover these
TOKEN_RE = re.compile(r"^[A-Za-z0-9_]{20,255}$")
GH_TIMEOUT = 5.0

# A fixed query: it only reads. Nothing from outside is ever put into it.
QUERY = """
query {
  viewer {
    login
    pullRequests(first: 10, states: OPEN, orderBy: {field: UPDATED_AT, direction: DESC}) {
      totalCount
      nodes {
        number title isDraft
        repository { nameWithOwner }
        commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
      }
    }
  }
  search(query: "is:pr is:open archived:false review-requested:@me", type: ISSUE, first: 10) {
    issueCount
    nodes {
      ... on PullRequest {
        number title
        repository { nameWithOwner }
        author { login }
      }
    }
  }
}
"""


def enabled(env=None) -> bool:
    env = os.environ if env is None else env
    return env.get("DESKWATCH_GITHUB", "").strip().lower() in ("1", "true", "yes", "on")


def clean_token(value: str | None) -> str | None:
    """The token if it looks like a GitHub token, else None (so nothing odd can reach a header)."""
    value = (value or "").strip()
    return value if TOKEN_RE.match(value) else None


def find_token(env=None) -> str | None:
    """GH_TOKEN, GITHUB_TOKEN, or the token the GitHub CLI keeps. Never cached on disk."""
    env = os.environ if env is None else env
    for var in ("GH_TOKEN", "GITHUB_TOKEN"):
        token = clean_token(env.get(var))
        if token:
            return token
    gh = shutil.which("gh")
    if gh is None:
        return None
    # A small environment: gh must not be pointed at another host or config by accident.
    keep = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "XDG_CONFIG_HOME", "GH_CONFIG_DIR")
    small = {k: env[k] for k in keep if k in env}
    try:
        out = subprocess.run(
            [gh, "auth", "token", "--hostname", "github.com"],
            capture_output=True, text=True, timeout=GH_TIMEOUT, stdin=subprocess.DEVNULL, env=small,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return clean_token(out.stdout) if out.returncode == 0 else None


@dataclass
class PullRequest:
    repo: str
    number: int
    title: str
    ci: str = ""  # success | failure | pending | "" (no checks)
    draft: bool = False
    author: str = ""


@dataclass
class GitHubData:
    state: str = "ok"  # ok | off | no_token | bad_token | no_access | rate_limited | offline | error
    login: str = ""
    mine: list[PullRequest] = field(default_factory=list)
    mine_total: int = 0
    reviews: list[PullRequest] = field(default_factory=list)
    reviews_total: int = 0
    checked_at: float = 0.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, so the token can never be sent to another place."""

    def redirect_request(self, *args, **kwargs):  # noqa: ANN002, ANN003
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class ApiError(Exception):
    """A failure with a fixed, token-free state name as its message."""


def _rate_limited(headers) -> bool:
    """GitHub marks a rate limit 403 with these headers; any other 403 is a missing permission."""
    if headers is None:
        return False
    return headers.get("x-ratelimit-remaining") == "0" or headers.get("retry-after") is not None


def query(token: str, opener=None) -> dict:
    """POST the fixed read-only query. Raises ApiError with a state name."""
    req = urllib.request.Request(
        API_URL,
        data=json.dumps({"query": QUERY}).encode(),
        method="POST",
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "deskwatch",
        },
    )
    try:
        with (opener or _OPENER).open(req, timeout=TIMEOUT) as resp:
            body = resp.read(MAX_RESPONSE + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise ApiError("bad_token") from None
        if exc.code == 429 or (exc.code == 403 and _rate_limited(exc.headers)):
            raise ApiError("rate_limited") from None
        if exc.code == 403:
            raise ApiError("no_access") from None
        raise ApiError("error") from None
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError, ValueError):
        raise ApiError("offline") from None
    if len(body) > MAX_RESPONSE:
        raise ApiError("error")
    try:
        doc = json.loads(body)
    except ValueError:
        raise ApiError("error") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("data"), dict):
        raise ApiError("error")
    errors = doc.get("errors")
    if errors:
        # A partial answer would show wrong counts (a missing part reads as zero), so it is not used.
        limited = isinstance(errors, list) and any(isinstance(e, dict) and e.get("type") == "RATE_LIMITED" for e in errors)
        raise ApiError("rate_limited" if limited else "error")
    return doc["data"]


def _text(value: object, limit: int = 200) -> str:
    return sanitize(value)[:limit] if isinstance(value, str) else ""


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _ci(node: dict) -> str:
    try:
        state = node["commits"]["nodes"][0]["commit"]["statusCheckRollup"]["state"]
    except (KeyError, IndexError, TypeError):
        return ""
    if state == "SUCCESS":
        return "success"
    if state in ("FAILURE", "ERROR"):
        return "failure"
    if state in ("PENDING", "EXPECTED"):
        return "pending"
    return ""


def parse(data: dict) -> GitHubData:
    """Turn the API answer into panel data. Anything unexpected is skipped."""
    out = GitHubData(checked_at=time.time())
    viewer = data.get("viewer") if isinstance(data.get("viewer"), dict) else {}
    out.login = _text(viewer.get("login"), 40)
    prs = viewer.get("pullRequests") if isinstance(viewer.get("pullRequests"), dict) else {}
    out.mine_total = _int(prs.get("totalCount"))
    for node in (prs.get("nodes") or [])[:MAX_ITEMS]:
        if not isinstance(node, dict) or not _int(node.get("number")):
            continue
        repo = node.get("repository") if isinstance(node.get("repository"), dict) else {}
        out.mine.append(PullRequest(
            _text(repo.get("nameWithOwner"), 80), node["number"], _text(node.get("title")),
            ci=_ci(node), draft=node.get("isDraft") is True,
        ))
    search = data.get("search") if isinstance(data.get("search"), dict) else {}
    out.reviews_total = _int(search.get("issueCount"))
    for node in (search.get("nodes") or [])[:MAX_ITEMS]:
        if not isinstance(node, dict) or not _int(node.get("number")):
            continue
        repo = node.get("repository") if isinstance(node.get("repository"), dict) else {}
        author = node.get("author") if isinstance(node.get("author"), dict) else {}
        out.reviews.append(PullRequest(
            _text(repo.get("nameWithOwner"), 80), node["number"], _text(node.get("title")),
            author=_text(author.get("login"), 40),
        ))
    return out


CI_ICON = {"success": ("✓", theme.GOOD), "failure": ("✗", theme.BAD), "pending": ("●", theme.WARN), "": ("·", theme.MUTED)}


class GitHubPanel(Panel):
    id = "github"
    title = "GitHub"
    rank = 35
    refresh_interval = 120.0

    def __init__(self) -> None:
        self._token: str | None = None
        self._last: GitHubData | None = None

    def collect(self) -> GitHubData:
        if not enabled():
            return GitHubData(state="off")
        if self._token is None:
            self._token = find_token()
        if self._token is None:
            return GitHubData(state="no_token")
        try:
            data = parse(query(self._token))
        except ApiError as exc:
            state = str(exc)
            if state == "bad_token":
                self._token = None  # look for a fresh one next time
            if self._last is not None and state in ("offline", "rate_limited"):
                # Keep showing the last answer, marked as stale.
                old = self._last
                return GitHubData(state, old.login, old.mine, old.mine_total, old.reviews, old.reviews_total, old.checked_at)
            return GitHubData(state=state)
        self._last = data
        return data

    def summary(self, data: GitHubData) -> str:
        return self.brief(data).plain or t(f"github.{data.state}")

    def status(self, data: GitHubData) -> Text:
        return self.brief(data)

    def brief(self, data: GitHubData) -> Text:
        if data.state == "off":
            return Text("")  # an opt-in panel stays out of the summary row until it is on
        out = Text(t("github.status_label") + " ", style=theme.MUTED)
        if data.state != "ok" and not data.checked_at:
            out.append(t(f"github.{data.state}_short"), style=theme.WARN)
            return out
        failing = sum(1 for p in data.mine if p.ci == "failure")
        out.append(f"{data.mine_total} ", style=theme.TEXT)
        out.append(t("github.prs", count=data.mine_total), style=theme.MUTED)
        if data.reviews_total:
            out.append(f"  {data.reviews_total} ", style=theme.ACCENT)
            out.append(t("github.to_review"), style=theme.MUTED)
        if failing:
            out.append(f"  ✗ {failing} ", style=theme.BAD)
            out.append(t("github.failing"), style=theme.MUTED)
        return out

    def alert(self, data: GitHubData) -> str | None:
        return "bad" if any(p.ci == "failure" for p in data.mine) else None

    def render(self, data: GitHubData, width: int, height: int) -> RenderableType:
        if data.state == "off":
            return Group(
                Text(t("github.off"), style=theme.MUTED),
                Text(t("github.off_hint"), style=theme.ACCENT),
            )
        if data.state != "ok" and not data.checked_at:
            return Text(t(f"github.{data.state}"), style=theme.WARN)
        rows: list[Text] = []
        head = Text(t("github.mine", count=data.mine_total), style=theme.TEXT)
        rows.append(head)
        if not data.mine:
            rows.append(Text("  " + t("github.none"), style=theme.MUTED))
        for pr in data.mine:
            icon, color = CI_ICON.get(pr.ci, CI_ICON[""])
            row = Text(f"  {icon} ", style=color)
            row.append(f"{pr.repo}#{pr.number} ", style=theme.ACCENT)
            row.append(pr.title, style=theme.MUTED if pr.draft else theme.TEXT)
            rows.append(row)
        rows.append(Text(t("github.reviews", count=data.reviews_total), style=theme.TEXT))
        if not data.reviews:
            rows.append(Text("  " + t("github.none"), style=theme.MUTED))
        for pr in data.reviews:
            row = Text("  ◆ ", style=theme.VIOLET)
            row.append(f"{pr.repo}#{pr.number} ", style=theme.ACCENT)
            row.append(pr.title, style=theme.TEXT)
            if pr.author:
                row.append(f"  @{pr.author}", style=theme.MUTED)
            rows.append(row)
        if data.state != "ok":
            rows.append(Text(t(f"github.{data.state}_short"), style=theme.WARN))
        elif height - len(rows) >= 3:
            rows.append(Text(""))
            rows.append(Text(t("github.footer"), style=theme.MUTED))
        for row in rows:
            row.no_wrap = True
            row.overflow = "ellipsis"
        return Group(*rows[: max(1, height)])
