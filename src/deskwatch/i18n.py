"""Translations.

A language pack is a plain JSON file of `key: text` pairs. It is data,
never code, and it is read with the standard `json` parser only.

Every pack, bundled or added by the user, goes through the same checks:

- the file is small (64 KB at most) and a regular file, not a symlink
- only keys that exist in the English base pack are kept
- each text is a string of at most 300 characters, with control and escape
  characters removed
- a text may only use the simple `{name}` placeholders the English text has
- a plural form is written as `key#one`, `key#few`, `key#many` or `key#other`
  and is only kept when `key` itself is in the base pack

Anything that fails is dropped and English is used for that key. Nothing is
ever fetched from the network.
"""

from __future__ import annotations

import json
import locale
import os
import re
import string
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Optional

BUNDLED_DIR = Path(__file__).parent / "locales"
BASE_LANG = "en"
MAX_FILE_BYTES = 64 * 1024
MAX_TEXT_CHARS = 300
_CODE = re.compile(r"^[a-z]{2,3}$")
_CONTROL = {c: None for c in list(range(0, 32)) + [127] + list(range(128, 160))}
PLURAL_FORMS = ("one", "few", "many", "other")
_NO_PLURAL = {"uz", "ko", "ja", "zh", "tr", "kk", "az", "vi", "id", "th"}  # the noun stays the same
_EAST_SLAVIC = {"ru", "uk", "be"}


def plural_form(code: str, n: int) -> str:
    """Which plural form a number takes in a language (a small part of CLDR)."""
    n = abs(n)
    if code in _NO_PLURAL:
        return "other"
    if code in _EAST_SLAVIC:
        if n % 10 == 1 and n % 100 != 11:
            return "one"
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return "few"
        return "many"
    return "one" if n == 1 else "other"


def _stem(key: str) -> tuple[str, str]:
    """Split `key#form` into the key and the plural form ('' for a plain key)."""
    stem, _, form = key.partition("#")
    return stem, form


def user_dir(env: Optional[Mapping[str, str]] = None) -> Path:
    """Folder for packs added by the user. They are treated as untrusted."""
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "deskwatch" / "lang"


def _placeholders(text: str) -> Optional[set]:
    """The `{name}` fields of a text, or None if it uses anything fancier."""
    names = set()
    try:
        for _, field, spec, conv in string.Formatter().parse(text):
            if field is None:
                continue
            if not field.isidentifier() or spec or conv:
                return None
            names.add(field)
    except ValueError:
        return None
    return names


def _read_json(path: Path) -> Optional[dict]:
    try:
        st = os.lstat(path)
        if not os.path.isfile(path) or os.path.islink(path) or st.st_size > MAX_FILE_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    return data if isinstance(data, dict) else None


def validate(data: Mapping[str, object], base: Mapping[str, str]) -> dict:
    """Keep only the entries of `data` that are safe and match the base pack."""
    clean = {}
    for key, value in data.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        stem, form = _stem(key)
        if stem not in base or (form and form not in PLURAL_FORMS):
            continue
        text = value.translate(_CONTROL)
        if not text or len(text) > MAX_TEXT_CHARS:
            continue
        allowed, used = _placeholders(base[stem]), _placeholders(text)
        if used is None or allowed is None or not used <= allowed:
            continue
        clean[key] = text
    return clean


def _load_base() -> dict:
    data = _read_json(BUNDLED_DIR / f"{BASE_LANG}.json") or {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


_BASE = _load_base()
_catalog: dict = {}
_current = BASE_LANG


def available(env: Optional[Mapping[str, str]] = None) -> list:
    """Language codes with a pack, bundled first, then the user's own."""
    codes = []
    for folder in (BUNDLED_DIR, user_dir(env)):
        try:
            names = sorted(p.stem for p in folder.glob("*.json"))
        except OSError:
            continue
        for name in names:
            if _CODE.match(name) and name not in codes:
                codes.append(name)
    if BASE_LANG in codes:
        codes.remove(BASE_LANG)
    return [BASE_LANG] + codes


def load(code: str, env: Optional[Mapping[str, str]] = None) -> dict:
    """The checked texts for one language; empty if it cannot be used."""
    if not _CODE.match(code) or code == BASE_LANG:
        return {}
    merged: dict = {}
    for folder in (BUNDLED_DIR, user_dir(env)):  # a user pack may refine a bundled one
        data = _read_json(folder / f"{code}.json")
        if data:
            merged.update(validate(data, _BASE))
    return merged


def detect(env: Optional[Mapping[str, str]] = None) -> str:
    """Pick a language from DESKWATCH_LANG or the system locale."""
    env = os.environ if env is None else env
    names = [env.get(v, "") for v in ("DESKWATCH_LANG", "LC_ALL", "LC_MESSAGES", "LANG")]
    try:
        names.append(locale.getlocale()[0] or "")
    except (ValueError, TypeError):
        pass
    wanted = available(env)
    for name in names:
        code = re.split(r"[_.@-]", name.strip().lower())[0] if name else ""
        if code in wanted:
            return code
    return BASE_LANG


def setup(code: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> str:
    """Select the language (None means auto-detect). Returns the code in use."""
    global _catalog, _current
    code = (code or detect(env)).strip().lower()
    _catalog = load(code, env)
    _current = code if (_catalog or code == BASE_LANG) else BASE_LANG
    return _current


def current() -> str:
    return _current


def next_language(env: Optional[Mapping[str, str]] = None) -> str:
    """Switch to the next available language (used by the `l` key)."""
    codes = available(env)
    i = codes.index(_current) if _current in codes else -1
    # A pack that cannot be used falls back to English; skip it, or `l` would
    # stop at English forever instead of reaching the packs after it.
    for step in range(1, len(codes) + 1):
        code = codes[(i + step) % len(codes)]
        if code == BASE_LANG or load(code, env):
            return setup(code, env)
    return setup(BASE_LANG, env)


def t(key: str, **params: object) -> str:
    """Text for `key` in the current language, falling back to English.

    When `n` or `count` is a whole number, the matching plural form
    (`key#one`, `key#few`, ...) is used if the pack has one.
    """
    n = params.get("n", params.get("count"))
    texts = [_catalog.get(key), _BASE.get(key)]
    if isinstance(n, int) and not isinstance(n, bool):
        texts.insert(0, _catalog.get(f"{key}#{plural_form(_current, n)}"))
        texts.insert(2, _BASE.get(f"{key}#{plural_form(BASE_LANG, n)}"))
    for text in texts:
        if text is None:
            continue
        try:
            return text.format_map(params)
        except (KeyError, IndexError, ValueError):
            continue
    return key


def span(seconds: float) -> str:
    """A length of time in two units: "3h 9m", or "2d 5h" from one day up."""
    secs = max(0, int(seconds))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    if d:
        return t("time.days", n=d) + " " + t("time.hours", n=h)
    return t("time.hours", n=h) + " " + t("time.minutes", n=rem // 60)


def age(seconds: float) -> str:
    """How long ago, in the largest whole unit: "now", "5m", "3h", "2d", "2w"."""
    secs = max(0, int(seconds))
    for size, key in ((7 * 86400, "time.weeks"), (86400, "time.days"), (3600, "time.hours"), (60, "time.minutes")):
        if secs >= size:
            return t(key, n=secs // size)
    return t("time.now")


_WINDOW = re.compile(r"^(\d{1,4})([hd])$")


def window(label: str) -> str:
    """A usage window such as "5h" or "7d" in the current language."""
    if label == "weekly":
        label = "7d"
    m = _WINDOW.match(label)
    if not m:
        return label
    return t("time.hours" if m.group(2) == "h" else "time.days", n=int(m.group(1)))


def keys() -> Iterable[str]:
    """The base keys (plural forms are variants of these, not keys of their own)."""
    return [k for k in _BASE if "#" not in k]
