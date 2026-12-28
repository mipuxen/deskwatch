# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- AI limit warnings: from 80% of a limit (`DESKWATCH_LIMIT_WARN`) the panel frame turns yellow and the summary row names the limit;
  from 95% it is red. Optional token budgets for agents that do not log their limits (`DESKWATCH_CLAUDE_BUDGET_5H=2M`).
- `processes` panel: the programs using the most CPU and memory. The servers panel shows each port's CPU and memory too.
- `today` panel: your commits and AI tokens since midnight, on one line.
- `github` panel (opt-in with `--github`): your open PRs with CI results and the reviews waiting for you. Read-only, only
  `api.github.com`, token from `gh auth token` or `GH_TOKEN` and kept in memory only.
- Plural forms in language packs (`key#one`, `key#few`, `key#many`): "1 conflict", "2 коммита".

### Fixed

- Time units (`5h`, `3d`, `2w`, `now`) are translated in every language instead of always showing English.
- The limit bars of one agent have the same width, so they line up.
- `--once` ends with a newline and leaves out the empty rows and the key help; `--compact --once` prints one strip and exits.
- Clearer Uzbek and Russian wording; unused chart texts removed from the packs.
- Git rows narrow the branch and name columns (with an ellipsis) so the changes and the age always fit.
- A short agents panel drops hints first and keeps the limit that warns in view.
- The README GIF shows all seven panels.

## [0.2.0] - 2026-12-07

### Added

- GitHub Actions CI, ruff linting, contributing guide, security policy, and issue and pull request templates.
- `deskwatch --version` also shows the folder and Python it runs from, so you can tell two installs apart.
- The installer warns about other, older `deskwatch` commands on your PATH and says how to remove them.
- README: an Update section and a troubleshooting row for an old copy that shadows the new one.
- `--no-color` option (the `NO_COLOR` environment variable does the same).

### Fixed

- The git panel switches off git's automatic maintenance, so reading a repo never leaves a lock file behind.

## [0.1.0]

First public version.

### Added

- Terminal dashboard with a summary row on top and compact panels that only take the room they need.
- `system` panel: CPU (also per core), memory, disk, load and uptime.
- `agents` panel: token usage (5h, 24h, 7d) for Claude Code, Codex CLI and Gemini CLI, and Codex rate limits, read from local logs only.
- `git` panel: branch, changes, ahead/behind and last commit of repos in your code folders. Read-only and offline.
  Choose folders with `--git-path`, `DESKWATCH_REPOS` or `~/.config/deskwatch/repos`.
- `servers` panel: listening TCP ports and the process that owns them, with ports reachable from other machines marked as exposed.
- Collapse, enlarge and hide panels with the mouse or the keyboard.
- `deskwatch status` (one line, for tmux or a prompt) and `deskwatch --compact` (small live strip).
- `--demo`, `--once`, `--list`, `--panels` and `--width` options.
- Interface languages: English, Uzbek, Russian and Korean, as validated data packs (`--lang`, `l` key).
- One-command installer for macOS and Linux, and plugin discovery for new panels.

[Unreleased]: https://github.com/mipuxen/deskwatch/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/mipuxen/deskwatch/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/mipuxen/deskwatch/releases/tag/v0.1.0
