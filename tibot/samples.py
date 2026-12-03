"""Offline previews and read-only latest-post samples."""

import time
from datetime import UTC, datetime

from .i18n import normalize_locale, text
from .models import Post, Translation
from .reset_context import bind_reset_context
from .sources import SourceError, TrackerSource, XSource
from .state import post_epoch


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


def latest_post(source: TrackerSource | XSource, metadata: dict[str, str]) -> Post:
    """Read the current source without modifying the polling cursor."""
    batch = source.fetch(None, metadata, initial=True)
    if not batch.posts:
        raise SourceError("No recent post is available.")
    latest = max(batch.posts, key=lambda item: (post_epoch(item), int(item.id)))
    return bind_reset_context(latest, {post.id: post for post in batch.posts})
