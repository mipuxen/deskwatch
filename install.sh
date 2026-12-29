#!/bin/sh
# deskwatch installer. It is short on purpose: read it before you run it.
#
#   curl -fsSL https://raw.githubusercontent.com/mipuxen/deskwatch/main/install.sh | sh
#
# What it does: checks for Python 3.9+, then installs deskwatch with pipx, uv
# or (if you have neither) into its own private virtual environment.
# It only writes inside that environment, one symlink in ~/.local/bin, and,
# if ~/.local/bin is not on your PATH, one line in your shell startup file
# (it tells you which). Set DESKWATCH_NO_PATH=1 to skip that last step.
# It never uses sudo and never touches your data. If another, older deskwatch
# is on your PATH (for example from `pip install`), it tells you how to remove
# it, but it does not delete it for you.
set -eu

# DESKWATCH_REF picks what to install: a release tag (v0.2.0), a commit, or a branch.
# Pin a tag or commit to get exactly the code you read; the default follows main.
REF="${DESKWATCH_REF:-main}"
case "$REF" in
  *[!A-Za-z0-9._/-]*|-*) printf 'deskwatch install: DESKWATCH_REF has characters a git ref cannot have\n' >&2; exit 1 ;;
esac
SPEC="${DESKWATCH_SPEC:-git+https://github.com/mipuxen/deskwatch@$REF}"

say() { printf '%s\n' "$*"; }
die() { printf 'deskwatch install: %s\n' "$*" >&2; exit 1; }

PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
    PY="$candidate"
    break
  fi
done
[ -n "$PY" ] || die "Python 3.9 or newer is needed. On macOS: brew install python@3.12"

# Where the new `deskwatch` command will live; used below to spot older copies.
TARGET="$HOME/.local/bin/deskwatch"

if command -v pipx >/dev/null 2>&1; then
  say "Installing with pipx..."
  pipx install --force --pip-args="--no-cache-dir" "$SPEC"
  if [ -n "${PIPX_BIN_DIR:-}" ]; then TARGET="$PIPX_BIN_DIR/deskwatch"; fi
elif command -v uv >/dev/null 2>&1; then
  say "Installing with uv..."
  uv tool install --force --reinstall "$SPEC"
  UV_BIN="$(uv tool dir --bin 2>/dev/null || true)"
  if [ -n "$UV_BIN" ]; then TARGET="$UV_BIN/deskwatch"; fi
else
  say "Installing into a private virtual environment..."
  DIR="${XDG_DATA_HOME:-$HOME/.local/share}/deskwatch"
  BIN="$HOME/.local/bin"
  "$PY" -m venv "$DIR/venv"
  # Old system pips nag about upgrades; update pip inside the venv first, quietly.
  "$DIR/venv/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
  # pip treats a git URL with the same version number as already installed, so
  # force a reinstall to pick up new changes. pip builds the new copy before it
  # removes the old one and puts the old one back if the install fails, so a
  # failed update never leaves you without a working deskwatch.
  "$DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-cache-dir --force-reinstall "$SPEC"
  mkdir -p "$BIN"
  ln -sf "$DIR/venv/bin/deskwatch" "$BIN/deskwatch"
fi

# Make sure `deskwatch` can be found: ~/.local/bin is where all three install
# paths put the command, but macOS does not have it on PATH by default.
BIN="$HOME/.local/bin"
NEED_NEW_SHELL=0
case ":$PATH:" in
  *":$BIN:"*) ;;
  *)
    LINE='export PATH="$HOME/.local/bin:$PATH"'
    case "$(basename "${SHELL:-}")" in
      zsh) RC="$HOME/.zshrc" ;;
      bash) if [ "$(uname)" = Darwin ]; then RC="$HOME/.bash_profile"; else RC="$HOME/.bashrc"; fi ;;
      *) RC="" ;;
    esac
    say ""
    if [ -n "$RC" ] && [ "${DESKWATCH_NO_PATH:-0}" != 1 ]; then
      if [ -f "$RC" ] && grep -qF "$LINE" "$RC" 2>/dev/null; then
        say "$BIN is already in $RC."
      else
        printf '\n# added by the deskwatch installer\n%s\n' "$LINE" >> "$RC"
        say "Added $BIN to your PATH in $RC (one line, at the end)."
      fi
      NEED_NEW_SHELL=1
    else
      say "$BIN is not on your PATH yet. Add this line to your shell startup file, then open a new terminal:"
      say "  $LINE"
    fi
    ;;
esac

# Look for other `deskwatch` commands on PATH. An old copy that comes first on
# PATH would keep showing the old version, so name it and say how to remove it.
FOUND_OTHER=0
FIRST=""
OLD_IFS="$IFS"
IFS=:
for dir in $PATH; do
  [ -n "$dir" ] || continue
  cand="$dir/deskwatch"
  [ -x "$cand" ] || continue
  [ -n "$FIRST" ] || FIRST="$cand"
  [ "$cand" -ef "$TARGET" ] && continue
  if [ "$FOUND_OTHER" = 0 ]; then
    say ""
    say "Note: found another deskwatch that is not the one just installed:"
    FOUND_OTHER=1
  fi
  if [ "$cand" = "$FIRST" ]; then
    say "  $cand   <- your shell runs this one first, so you would see the old version"
  else
    say "  $cand"
  fi
done
IFS="$OLD_IFS"

if [ "$FOUND_OTHER" = 1 ]; then
  say "It is probably an older install. To remove it (this installer does not delete it for you):"
  say "  python3 -m pip uninstall deskwatch      # if it came from pip install"
  say "  deactivate                              # if it is inside an active virtual environment"
  say "Then open a new terminal and check with:  deskwatch --version"
fi

say ""
say "Done. Run:  deskwatch"
if [ "$NEED_NEW_SHELL" = 1 ]; then
  say "First open a new terminal tab (or run:  exec \$SHELL -l)."
else
  # A shell remembers where it found a command; forget it so the new copy is used.
  say "If you still see an old version, run:  hash -r   (or open a new terminal tab)"
fi
say "No agent logs yet? Try:  deskwatch --demo"
