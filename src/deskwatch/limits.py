"""Usage limit warnings: when a limit counts as "close" and "reached".

A panel can report an alert level through `Panel.alert()`. The dashboard
then paints that panel's frame yellow (warn) or red (bad), and the summary
row names what is close to its limit.

The warn threshold is 80% by default; `DESKWATCH_LIMIT_WARN` changes it
(any number from 1 to 99). The bad threshold is always 95%.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Optional

DEFAULT_WARN = 80.0
BAD_AT = 95.0

WARN = "warn"
BAD = "bad"
_ORDER = {None: 0, WARN: 1, BAD: 2}


def warn_at(env: Optional[Mapping[str, str]] = None) -> float:
    """The percent from which a limit counts as close."""
    env = os.environ if env is None else env
    try:
        value = float(env.get("DESKWATCH_LIMIT_WARN", "") or DEFAULT_WARN)
    except ValueError:
        return DEFAULT_WARN
    return value if 1 <= value < BAD_AT else DEFAULT_WARN


def level(percent: float, warn: Optional[float] = None) -> Optional[str]:
    """None, "warn" or "bad" for a used percent."""
    warn = warn_at() if warn is None else warn
    if percent >= BAD_AT:
        return BAD
    if percent >= warn:
        return WARN
    return None


def worst(levels) -> Optional[str]:
    """The most serious of several levels."""
    out = None
    for item in levels:
        if _ORDER.get(item, 0) > _ORDER[out]:
            out = item
    return out


_AMOUNT = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([kKmMgG]?)\s*$")
MAX_AMOUNT = 10**15  # tokens; larger budgets are read as typos
_SCALE = {"": 1, "k": 1_000, "m": 1_000_000, "g": 1_000_000_000}


def parse_amount(text: str) -> int:
    """A token amount like 500k, 2M or 1500000. 0 when it cannot be read."""
    m = _AMOUNT.match(text or "")
    if not m:
        return 0
    value = float(m.group(1)) * _SCALE[m.group(2).lower()]
    # A number too long for a float becomes infinity; no real budget is that big.
    return int(value) if value < MAX_AMOUNT else 0


def budgets(agent_id: str, env: Optional[Mapping[str, str]] = None) -> dict[str, int]:
    """Token budgets the user set for one agent: {"5h": tokens, "24h": tokens}.

    Read from DESKWATCH_<AGENT>_BUDGET_5H and DESKWATCH_<AGENT>_BUDGET_24H,
    for example DESKWATCH_CLAUDE_BUDGET_5H=2M. Useful for agents whose logs
    do not contain their plan limits (Claude Code, Gemini CLI).
    """
    env = os.environ if env is None else env
    out = {}
    for window in ("5h", "24h"):
        amount = parse_amount(env.get(f"DESKWATCH_{agent_id.upper()}_BUDGET_{window.upper()}", ""))
        if amount > 0:
            out[window] = amount
    return out
