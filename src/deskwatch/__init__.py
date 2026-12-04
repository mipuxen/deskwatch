"""deskwatch: one terminal dashboard for agents, repos, servers and system stats.

Read-only by design. Nothing is deleted and nothing leaves the machine.
"""

import sys

__version__ = "0.1.0"

MIN_PYTHON = (3, 11)


def check_python(version_info=None) -> None:
    """Stop with a readable message on an unsupported Python."""
    version_info = version_info or sys.version_info
    if tuple(version_info[:2]) < MIN_PYTHON:
        found = ".".join(str(x) for x in tuple(version_info[:3]))
        needed = ".".join(str(x) for x in MIN_PYTHON)
        raise SystemExit(
            f"deskwatch needs Python {needed} or newer, but this is Python {found}.\n"
            "Install a newer Python (for example `brew install python@3.12` on macOS),\n"
            "then create the virtual environment with it: python3.12 -m venv .venv"
        )


check_python()
