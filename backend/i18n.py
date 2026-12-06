import json
import os
from collections.abc import Mapping
from functools import cache
from pathlib import Path

from . import language_store

LOCALES = Path(__file__).resolve().parent / "locales"
SUPPORTED = ("uk", "en")
_ENV_ORDER = ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG")

_cached: str | None = None
_override: str | None = None


def resolve(preference: str, env: Mapping[str, str] = os.environ) -> str:
    if preference in SUPPORTED:
        return preference
    for name in _ENV_ORDER:
        value = (env.get(name) or "").strip()
        if value:
            return "uk" if value.lower().startswith("uk") else "en"
    return "en"


def current_language() -> str:
    global _cached
    if _override in SUPPORTED:
        return _override
    if _cached is None:
        _cached = resolve(language_store.load_preference())
    return _cached


def reset_cache() -> None:
    global _cached
    _cached = None


def set_preference(value: str) -> None:
    language_store.save_preference(value)
    reset_cache()


def set_language_override(lang: str | None) -> None:
    global _override
    _override = lang if lang in SUPPORTED else None


@cache
def _catalog(lang: str) -> dict[str, str]:
    try:
        data = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def t(key: str, **params: object) -> str:
    text = _catalog(current_language()).get(key)
    if text is None:
        text = _catalog("en").get(key, key)
    for name, value in params.items():
        text = text.replace("{" + name + "}", str(value))
    return text
