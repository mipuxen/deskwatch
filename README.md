<p align="center">
  <img src="docs/banner.png" width="900" alt="deskwatch: one terminal dashboard for AI agents, git repos, servers and system stats">
</p>

<p align="center">
  Read-only. Nothing leaves your machine, unless you turn on the GitHub panel.
</p>

<p align="center">
  <a href="https://github.com/mipuxen/deskwatch/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/mipuxen/deskwatch/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
  <img alt="MIT license" src="https://img.shields.io/badge/license-MIT-green">
  <img alt="Read-only" src="https://img.shields.io/badge/mode-read--only-5fd787">
  <img alt="No network" src="https://img.shields.io/badge/network-off%20by%20default-5fd7ff">
</p>

<p align="center">
  <img src="docs/demo.gif" width="900" alt="deskwatch with demo data: the summary row and the System, Today, AI agents, Git repos, GitHub, Servers and Processes panels, then collapsing and enlarging a panel and switching to Uzbek">
</p>

## What it is

deskwatch is a small Python program that draws a live dashboard in your terminal with [rich](https://github.com/Textualize/rich).
Every part of the dashboard is a panel, and every panel is one module you can add or delete.
A summary row at the top shows the headline numbers of every panel, and the panels below only take the room they need.

| Panel | Shows | Status |
|---|---|---|
| `system` | CPU (also per core), memory, disk, load, uptime | ready |
| `agents` | token usage (5h, 24h, 7d) and limits for Claude Code, Codex CLI and Gemini CLI | ready |
| `git` | branch, changes, ahead/behind and last commit of the git repos in your code folders (read-only, no network) | ready |
| `servers` | the TCP ports this machine listens on and which process owns them, with the ones open to the network marked (local, read-only) | ready |
| `processes` | the programs using the most CPU and memory right now (local, read-only) | ready |
| `today` | your commits and AI tokens since midnight, on one line (local, read-only) | ready |
| `github` | your open PRs with CI results and the reviews waiting for you (opt-in with `--github`, read-only) | ready |

## Install

One command (macOS and Linux, needs Python 3.9 or newer, which macOS already has):

```bash
curl -fsSL https://raw.githubusercontent.com/mipuxen/deskwatch/main/install.sh | sh
```

[`install.sh`](install.sh) is short, read it first if you like. It uses `pipx` or `uv` if you have them, and otherwise a private
virtual environment, and it never uses `sudo`. It installs the latest `main`; to install one exact version, pin it:
`curl -fsSL ... | DESKWATCH_REF=<tag or commit> sh`. Then:

```bash
deskwatch
```

If your shell says `command not found`, the installer prints the one line to add to `~/.zshrc` (macOS) or `~/.bashrc`.

**No agent logs yet?** Run `deskwatch --demo` to see everything with made-up data. Nothing is read from your machine in demo mode.

### Other ways to install

```bash
pipx install git+https://github.com/mipuxen/deskwatch        # pipx
uv tool install git+https://github.com/mipuxen/deskwatch     # uv
python3 -m venv ~/.deskwatch && ~/.deskwatch/bin/pip install git+https://github.com/mipuxen/deskwatch
```

The last one needs no extra tools and works even with an old pip.

### Update

Run the same one-line installer again. It replaces the old copy, whichever of the three ways it was installed:

```bash
curl -fsSL https://raw.githubusercontent.com/mipuxen/deskwatch/main/install.sh | sh
deskwatch --version   # shows the version and the folder it runs from
```

If it finds another, older `deskwatch` on your PATH (for example from an earlier `pip install`), it names it and tells you how to
remove it. It never deletes it for you.

To remove it: `pipx uninstall deskwatch`, or `uv tool uninstall deskwatch`, or delete `~/.local/share/deskwatch` and `~/.local/bin/deskwatch` if you used the installer's virtual environment.

On macOS and Windows `psutil` is installed automatically for full system stats. On Linux deskwatch reads `/proc` and needs nothing extra.

## Quick tour

1. Run `deskwatch`. All panels are visible and expanded.
2. Click the icons in a panel's title bar, or use the keys, to collapse, enlarge or hide it.
3. Press `q` to quit.

| Action | Mouse | Keyboard |
|---|---|---|
| Collapse or expand a panel | click `▾` | `c` |
| Enlarge a panel to the full screen | click `□` | `f` |
| Hide a panel | click `×` | `x` |
| Bring a hidden panel back | click its chip in the bottom bar | `a` restores all |
| Move the selection | click a panel | `Tab` |
| Leave full screen | click `■` | `Esc` |
| Switch language | | `l` |
| Quit | | `q` |

macOS Terminal.app does not send mouse clicks to programs, so use the keys there (iTerm2, Ghostty, WezTerm, Kitty and
most other terminals support clicks). The layout is two columns, and one column on terminals narrower than 80 columns.

| Option | Meaning |
|---|---|
| `--lang CODE` | interface language: `en`, `uz`, `ru`, `ko` (default: your system language) |
| `--demo` | made-up data, nothing is read from your machine |
| `--list` | list the available panels |
| `--panels id,id` | show only these panels, in this order |
| `--once` | print one snapshot and exit |
| `--width N` | with `--once`, the snapshot width |
| `status` | print a one-line summary and exit |
| `--compact` | small live strip instead of the full dashboard |
| `--no-color` | no colors, only bold and dim (`NO_COLOR=1` does the same) |
| `--github` | turn on the GitHub panel (the only panel that uses the network, see below) |

## Configuration

deskwatch needs no config file. Everything below is optional.

| Setting | What it does |
|---|---|
| `--lang CODE` or `DESKWATCH_LANG` | interface language (default: from `LC_ALL`, `LC_MESSAGES` or `LANG`) |
| `--git-path DIR` (repeatable) or `DESKWATCH_REPOS` | folders the git panel searches (separate several with `:` in the variable) |
| `~/.config/deskwatch/repos` | the same list, one folder per line; `XDG_CONFIG_HOME` moves it |
| `~/.config/deskwatch/lang/xx.json` | a language pack for this machine only |
| `CLAUDE_CONFIG_DIR`, `CODEX_HOME` | where the agents panel looks for Claude Code and Codex CLI logs |
| `--panels id,id` | show only these panels, in this order |
| `DESKWATCH_LIMIT_WARN` | percent from which an AI limit counts as close (default `80`; from `95` it is red) |
| `DESKWATCH_<AGENT>_BUDGET_5H`, `..._24H` | your own token budget for an agent, for example `DESKWATCH_CLAUDE_BUDGET_5H=2M` |
| `--github` or `DESKWATCH_GITHUB=1` | turn on the GitHub panel |
| `DESKWATCH_PLUGINS` | third-party panel plugins to load, by name (comma-separated, or `all`); none by default |
| `GH_TOKEN`, `GITHUB_TOKEN` | token for the GitHub panel; without one it asks `gh auth token` |

The order of the git settings is: `--git-path` or `DESKWATCH_REPOS`, then the config file, then the current folder
and the common code folders.

## Background modes

For when the full dashboard is too much.

```bash
deskwatch status            # one line, then exits
deskwatch --compact         # small live strip, Ctrl+C quits
```

`deskwatch status` prints something like `AI ● Claude Code 569.3k/24h │ CPU 4%  MEM 38%  DISK 41%`. It is plain text, so it fits a tmux status bar:

```tmux
set -g status-interval 10
set -g status-right '#(deskwatch status) '
```

or a shell prompt (`PS1`, a starship custom module). `--panels` works here too, for example `deskwatch status --panels system`.

`deskwatch --compact` shows one colored row per panel and updates in place. Run it in a small terminal pane or at the bottom of a tmux window.
Every panel gets its compact text from its `status()` method, which defaults to the collapsed summary, so new panels appear in both modes.

## About the agents panel

It reads the logs that the agents already keep on your machine: `~/.claude/projects`, `~/.codex/sessions` and `~/.gemini/tmp`
(`CLAUDE_CONFIG_DIR` and `CODEX_HOME` are respected). Files are read incrementally, so it stays light with large logs.

- Usage covers the last 5 hours, 24 hours and 7 days. A message that is logged several times while it streams is counted once,
  with the largest usage that was logged. Cache re-reads are not counted as usage.
- **Claude Code** and **Gemini CLI** do not write their plan limits to local files, so only usage is shown for them.
- **Codex CLI** writes its rate limits to its logs, so those are shown as bars with the time left until reset.
- An agent with no logs in the last 7 days says so, and shows which folder it looked in.

**Limit warnings.** When a limit reaches 80%, the panel's frame turns yellow, a `⚠` appears before its title, and the summary row
says which limit it is (`⚠ Codex 5h 84%`). From 95% it is red. Set `DESKWATCH_LIMIT_WARN=70` to be warned earlier.

Claude Code and Gemini CLI do not log their limits, so you can give them a budget of your own. deskwatch then shows usage against it
and warns the same way:

```bash
export DESKWATCH_CLAUDE_BUDGET_5H=2M      # tokens per 5 hours
export DESKWATCH_GEMINI_BUDGET_24H=500k   # tokens per 24 hours
```

The numbers are yours to choose; they are an estimate, not your real plan limit.

## About the today panel

One line about today's work: how many commits you made since midnight (in the repos the git panel watches, on local branches, by your
`user.email`, merges not counted) and how many tokens your AI agents used since midnight. With more room it lists them per repo and per
agent. It runs only `git config` and `git log`, with the same safety settings as the git panel.

## About the git panel

It finds git repositories in the folder you start deskwatch from and in common code folders in your home (`code`, `projects`, `dev`,
`src`, `Developer`, `work`, `repos`, `git`, `workspace`), one or two levels deep, and shows each one's branch, number of changed and
new files, commits ahead and behind, and last commit.

**Choose the folders yourself** if your repos live somewhere else. Any one of these works, the first that is set wins:

```bash
deskwatch --git-path ~/projects --git-path ~/work    # for this run only
export DESKWATCH_REPOS=~/projects:~/work             # in your shell profile
```

or put one folder per line in `~/.config/deskwatch/repos` (lines starting with `#` are comments). Each folder can be a repo itself or a
folder that holds repos.

deskwatch never opens the folders that macOS protects with a privacy prompt (`Documents`, `Desktop`, `Downloads`, `Library`, `Pictures`,
`Movies`, `Music`, iCloud, `Dropbox` and `OneDrive`) while it searches, so it cannot cause a "would like to access files" prompt. If a repo lives in one of them, name that
folder with `--git-path` and macOS will ask you once, because you chose it. Each refresh reads repos for at most 3 seconds, and the rest
are read on the next refresh, so one slow repo cannot hold up the panel.

It only runs `git status` and `git log`. It never fetches, pulls or commits, so ahead and behind are counted against the last fetch you
did yourself. Git runs with optional locks off, so not even the index is rewritten, and with the repository's own fsmonitor and hooks
settings switched off. At most 20 repositories are shown, and symlinked folders are skipped.

## About the servers panel

It lists the TCP ports your machine is listening on and the process that owns each one. A port bound to every network interface
(`0.0.0.0` or `::`) is marked **exposed**, because other machines on the network can reach it. Ports bound to `127.0.0.1` are **local**.

On Linux it reads `/proc`, and on macOS and Windows it uses psutil (with `lsof` as the macOS fallback). It never connects to anything, and
processes of other users show as unknown because the system does not let you look inside them. When there is room, each port also shows
its program's CPU and memory.

## About the processes panel

The programs using the most CPU right now, with their memory, plus the one using the most memory if it is not already listed. It reads
the process list the system already shows (psutil when it is installed, `/proc` on Linux, `ps` on macOS) and never stops or signals a
process.

## About the GitHub panel

Your open pull requests with their CI result (`✓` passed, `✗` failed, `●` running), and the pull requests waiting for your review.
A failing check turns the frame red.

**It is off until you turn it on**, because it is the only panel that uses the network:

```bash
deskwatch --github          # or: export DESKWATCH_GITHUB=1
```

When it is on:

- It sends one fixed, read-only query to `https://api.github.com/graphql` every 2 minutes. No other host is contacted, redirects are
  refused, and nothing on GitHub is ever changed.
- If you have set a proxy (`HTTPS_PROXY`), the request goes through it, as it does for other programs. The proxy only sees an
  encrypted connection to `api.github.com`.
- The token comes from `GH_TOKEN` or `GITHUB_TOKEN`, or else from `gh auth token` if you are signed in to the
  [GitHub CLI](https://cli.github.com). It is kept in memory only: never written to disk, never shown, never put in an error message.
- What GitHub sends back is size-capped and stripped of control characters before it is drawn.
- When GitHub cannot be reached, the panel keeps showing the last answer and says it is offline.
- The totals count all your open PRs, but the query fetches only the 10 most recent, so CI results and the "failing" count cover
  those 10.

## Languages

The interface is available in English, Uzbek (`uz`), Russian (`ru`) and Korean (`ko`). deskwatch picks the language of your system
(`LANG`), or use `--lang ko`, or set `DESKWATCH_LANG=uz`, or press `l` inside the dashboard to switch. Agent names, units and
numbers are not translated.

To add or fix a language, copy [`src/deskwatch/locales/en.json`](src/deskwatch/locales/en.json) to `xx.json` (a two or three letter code),
translate the values, and keep the `{placeholders}` as they are. Then either open a pull request that adds the file to
`src/deskwatch/locales/`, or put it in `~/.config/deskwatch/lang/xx.json` to use it on your machine only.

Language packs are data, never code, so they cannot run anything. Every pack goes through the same checks: the file is small and a
regular file, only keys from the English pack are accepted, texts are short and stripped of control characters, and only simple
`{name}` placeholders are allowed. Anything that fails the checks falls back to English. Packs are never downloaded.

## Add a panel

Create `src/deskwatch/panels/mypanel.py`:

```python
from rich.text import Text
from deskwatch.panel import Panel


class MyPanel(Panel):
    id = "mine"
    title = "My panel"
    refresh_interval = 2.0

    def collect(self):
        # Runs on a background thread. Read only, never write.
        return {"answer": 42}

    def render(self, data, width, height):
        return Text(f"answer: {data['answer']}")
```

It shows up on the next start. To remove a panel, delete its file. Packages can also provide panels through the `deskwatch.panels` entry point group. Such a plugin is someone else's code and may not be read-only, so deskwatch loads it only when you name it: `DESKWATCH_PLUGINS=myplugin` (or `all`). `deskwatch --list` shows the installed plugins that are off.
Each panel runs on its own thread, so a slow or crashing panel only affects its own frame.

## Privacy and safety

- **Read-only.** It reads files and system counters. It never writes, deletes or changes anything.
- **Offline by default.** Nothing is sent anywhere. The one exception is the GitHub panel, which stays off until you start
  deskwatch with `--github`, and then only reads from `api.github.com` (see above).
- **Safe output.** Text that comes from files or processes is stripped of control characters before it is drawn.
- **Nothing changes in your repos.** The git panel only runs `git status` and `git log`, with locks and repo-defined commands switched off.
- **Small footprint.** Logs are read incrementally with size caps, and symlinks are not followed.

## Troubleshooting

| Problem | What to do |
|---|---|
| `command not found: deskwatch` | Open a new terminal tab. The installer adds `~/.local/bin` to your PATH in `~/.zshrc` (or `~/.bash_profile`/`~/.bashrc`) for you; if your shell is something else it prints the line to add. Set `DESKWATCH_NO_PATH=1` to stop it editing that file. |
| `File "setup.py" or "setup.cfg" not found` | An old pip is trying an editable install. Use the install command above, or run `python -m pip install --upgrade pip` first. |
| Still the old version after updating (for example the history charts are back, or no `l language` hint at the bottom) | Another copy comes first on your PATH. Run `which -a deskwatch` to see every copy and `deskwatch --version` to see which one runs. Remove the old one (`python3 -m pip uninstall deskwatch` if it came from pip), then run `hash -r` or open a new terminal. |
| Clicking icons does nothing | You are probably in macOS Terminal.app. Use the keys (`c`, `f`, `x`, `Tab`). |
| An agent shows "no activity" | It has no log files from the last 7 days in the folder shown under its name. |
| The language is wrong | Use `--lang xx`, `DESKWATCH_LANG=xx`, or press `l`. |
| `deskwatch needs Python 3.9 or newer` | Install a newer Python (`brew install python@3.12`) and run the installer again. |
| The screen looks cramped or garbled | Use a terminal with true colour and Unicode, at least 80 columns wide. |

## Develop it

```bash
git clone https://github.com/mipuxen/deskwatch
cd deskwatch
python3 -m venv .venv && source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
pytest
```

Upgrade pip first: versions before 21.3 cannot install the project in editable mode. Check with `which deskwatch`: it should point into `.venv`. If it does
not, the install failed and your shell is running another copy.

## License

MIT, see [LICENSE](LICENSE).
