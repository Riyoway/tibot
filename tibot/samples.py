"""Shared sample posts for offline previews and explicit notification tests."""

import time
from datetime import UTC, datetime

from .i18n import normalize_locale, text
from .models import Post, Translation


def sample_post() -> Post:
    return Post(
        id=str(time.time_ns() // 1_000_000),
        text=text("demo.text", "en"),
        created_at=datetime.now(UTC).isoformat(),
        source="demo",
    )


def sample_notification(language: str = "en") -> tuple[Post, Translation]:
    """Build a labeled sample without calling a source or translation service."""
    language = normalize_locale(language)
    return (
        sample_post(),
        Translation(text("demo.text", language), "demo", target_language=language),
    )
