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
# It never uses sudo and never touches your data.
set -eu

SPEC="${DESKWATCH_SPEC:-git+https://github.com/mipuxen/deskwatch}"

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

if command -v pipx >/dev/null 2>&1; then
  say "Installing with pipx..."
  pipx install --force --pip-args="--no-cache-dir" "$SPEC"
elif command -v uv >/dev/null 2>&1; then
  say "Installing with uv..."
  uv tool install --force --reinstall "$SPEC"
else
  say "Installing into a private virtual environment..."
  DIR="${XDG_DATA_HOME:-$HOME/.local/share}/deskwatch"
  BIN="$HOME/.local/bin"
  "$PY" -m venv "$DIR/venv"
  # Old system pips nag about upgrades; update pip inside the venv first, quietly.
  "$DIR/venv/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
  # Remove any old copy first: pip treats a git URL with the same version number as
  # already installed, so without this a re-run would not pick up new changes.
  "$DIR/venv/bin/python" -m pip uninstall --quiet --yes deskwatch >/dev/null 2>&1 || true
  "$DIR/venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-cache-dir "$SPEC"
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

say ""
say "Done. Run:  deskwatch"
if [ "$NEED_NEW_SHELL" = 1 ]; then
  say "First open a new terminal tab (or run:  exec \$SHELL -l)."
fi
say "No agent logs yet? Try:  deskwatch --demo"
