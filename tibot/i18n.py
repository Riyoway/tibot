"""Local, deterministic interface translations with an English fallback."""

import json
from functools import cache
from pathlib import Path
from typing import Any

DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES = ("en", "ja", "ko", "zh-CN", "zh-TW")
LANGUAGE_NAMES = {
    "en": "English",
    "ja": "日本語",
    "ko": "한국어",
    "zh-CN": "简体中文",
    "zh-TW": "繁體中文",
}
# These are Discord's exact locale identifiers. Command names stay English.
DISCORD_LOCALES = {"ja": "ja", "ko": "ko", "zh-CN": "zh-CN", "zh-TW": "zh-TW"}
_LOCALES = Path(__file__).parent / "locales"


def resolve_locale(value: Any) -> str | None:
    """Resolve supported language tags without collapsing Chinese scripts."""
    value = getattr(value, "value", value)
    tag = str(value or "").strip().lower().replace("_", "-")
    parts = tag.split("-")
    if parts[0] in ("en", "ja", "ko"):
        return parts[0]
    if parts[0] == "zh":
        # An explicit script takes precedence over the region.
        if "hant" in parts:
            return "zh-TW"
        if "hans" in parts:
            return "zh-CN"
        if tag in ("zh-tw", "zh-hk", "zh-mo"):
            return "zh-TW"
        if tag in ("zh", "zh-cn", "zh-sg"):
            return "zh-CN"
    return None


def normalize_locale(value: Any, fallback: str = DEFAULT_LANGUAGE) -> str:
    """Return a safe catalog name; unsupported input falls back to English."""
    return resolve_locale(value) or resolve_locale(fallback) or DEFAULT_LANGUAGE


@cache
def catalog(language: str) -> dict[str, str]:
    """Load the checked-in catalogs once. Duplicate keys are a packaging error."""
    entries: dict[str, str] = {}
    for path in sorted((_LOCALES / normalize_locale(language)).glob("*.json")):
        values = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(values, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in values.items()
        ):
            raise ValueError(f"Invalid language catalog: {path.name}")
        if entries.keys() & values.keys():
            raise ValueError(f"Duplicate language keys: {path.name}")
        entries.update(values)
    return entries


def text(key: str, locale: str = DEFAULT_LANGUAGE, **values: Any) -> str:
    """Format a message, falling back per key to English when needed."""
    english = catalog(DEFAULT_LANGUAGE)
    template = catalog(normalize_locale(locale)).get(key, english.get(key))
    if template is None:
        raise KeyError(f"Unknown language key: {key}")
    return template.format(**values)
