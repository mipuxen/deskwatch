# Contributing to deskwatch

Thanks for helping! deskwatch is small on purpose, so most changes are easy to review. This page tells you how to run it, how the
code is laid out, and what a good pull request looks like.

## The rules the project keeps

These are what make deskwatch safe to run on any machine, so a pull request has to keep them:

- **Read-only.** Nothing is written, deleted or changed on the machine. A panel's `collect()` only reads.
- **Offline.** No network code, no telemetry, nothing is sent anywhere.
- **Safe output.** Any text that comes from a file, a process or a repo (names, branches, commit messages) goes through
  `sanitize()` before it is drawn, so it cannot inject terminal escape codes.
- **Python 3.9 and up.** Use `from __future__ import annotations`; do not use syntax newer than 3.9 at runtime.
- **A slow panel must not slow the dashboard.** Work happens on the panel's own thread and is bounded (timeouts, size caps, no symlink following).

## Set up

```bash
git clone https://github.com/mipuxen/deskwatch
cd deskwatch
python3 -m venv .venv && source .venv/bin/activate
python -m pip install --upgrade pip      # pip older than 21.3 cannot install the project in editable mode
pip install -e ".[dev]"
pytest
deskwatch --demo                         # try it with made-up data
```

## How the code is organised

| Path | What it does |
|---|---|
| `src/deskwatch/panels/` | One module per panel (`system`, `agents`, `today`, `git`, `github`, `servers`, `processes`). Add a panel by adding a file. |
| `src/deskwatch/panel.py` | The `Panel` base class, the background worker and `sanitize()` |
| `src/deskwatch/layout.py` | Grid, frames, summary row and click regions (pure functions, easy to test) |
| `src/deskwatch/app.py` | Command line and the live loop |
| `src/deskwatch/locales/` | One JSON file per language |
| `src/deskwatch/demo.py` | Made-up data for `--demo`, screenshots and tests |
| `tests/` | pytest tests, one file per area |

### Adding a panel

Create `src/deskwatch/panels/mypanel.py` with one `Panel` subclass. Set `id`, `title`, `rank` (its place in the grid) and
`refresh_interval`, then implement:

- `collect()` runs on a background thread and must be read-only. Keep it bounded.
- `render(data, width, height)` returns a rich renderable. Do not fill the whole height with decoration: panels only take the room their content needs.
- `summary()`, `status()` and `brief()` give the one-line texts for the collapsed view, `deskwatch status` and the summary row.

Add the panel's texts to `src/deskwatch/locales/en.json` (and, if you can, the other languages), add a demo version in
`src/deskwatch/demo.py`, and write tests. A panel that needs a new dependency should work without it and use it only when it is installed.

### Translations

Copy `src/deskwatch/locales/en.json` to `xx.json` (two or three letter code), translate the values and keep the `{placeholders}`.
Packs are data, never code, and are validated when loaded. A text that depends on a number can have plural forms: add `key#one`, `key#few` or `key#many` next to `key` (the plain
`key` is the fallback); `i18n.plural_form()` says which form a number takes in your language. Check how it looks with `deskwatch --demo --lang xx` at a narrow and a wide
terminal; texts are measured, but long translations can still be cut.

## Pull requests

1. Branch from `develop` and open the pull request against `develop`. Releases go from `develop` to `main` in their own pull request.
2. Keep a pull request to one change. Small and focused is easier and faster to review.
3. Run `pytest` before you push. If your change affects what is on screen, also run `deskwatch --demo` at a small and a large terminal size.
4. Write code comments in English, and say *why*, not *what*.
5. Describe what changed and how you checked it. A screenshot helps for visual changes.

By contributing you agree that your work is released under the [MIT license](LICENSE).

## Reporting problems

Open an [issue](https://github.com/mipuxen/deskwatch/issues) with your OS, terminal, Python version (`python3 --version`) and
`deskwatch --version`. For a security problem, read [SECURITY.md](SECURITY.md) instead of opening a public issue.
