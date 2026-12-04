#!/bin/sh
# deskwatch installer. It is short on purpose: read it before you run it.
#
#   curl -fsSL https://raw.githubusercontent.com/mipuxen/deskwatch/main/install.sh | sh
#
# What it does: checks for Python 3.9+, then installs deskwatch with pipx, uv
# or (if you have neither) into its own private virtual environment.
# It only writes inside that environment and, for the venv case, one
# symlink in ~/.local/bin. It never uses sudo and never touches your data.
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
  pipx install --force "$SPEC"
elif command -v uv >/dev/null 2>&1; then
  say "Installing with uv..."
  uv tool install --force "$SPEC"
else
  say "Installing into a private virtual environment..."
  DIR="${XDG_DATA_HOME:-$HOME/.local/share}/deskwatch"
  BIN="$HOME/.local/bin"
  "$PY" -m venv "$DIR/venv"
  "$DIR/venv/bin/python" -m pip install --quiet --upgrade "$SPEC"
  mkdir -p "$BIN"
  ln -sf "$DIR/venv/bin/deskwatch" "$BIN/deskwatch"
  case ":$PATH:" in
    *":$BIN:"*) ;;
    *)
      say ""
      say "$BIN is not on your PATH yet. Add this line to ~/.zshrc (macOS) or ~/.bashrc, then open a new terminal:"
      say "  export PATH=\"\$HOME/.local/bin:\$PATH\""
      ;;
  esac
fi

say ""
say "Done. Run:  deskwatch"
say "No agent logs yet? Try:  deskwatch --demo"
