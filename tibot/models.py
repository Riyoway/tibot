"""Domain values and the records returned by the persistence layer."""

from dataclasses import dataclass, field
from typing import Literal, NotRequired, TypedDict

from .i18n import resolve_locale


@dataclass(frozen=True)
class Post:
    id: str
    text: str
    created_at: str
    username: str = "thsottiaux"
    canonical_id: str = ""
    is_reply: bool = False
    source: str = "x"
    reply_to_id: str = ""
    quoted_post_id: str = ""
    # Derived only from observed same-author references, never time proximity.
    # Scalar defaults keep old outbox JSON and translation-cache keys compatible.
    reset_context_id: str = ""
    # "unspecified" is an untyped parent; "unknown" retains an ambiguity guard
    # for mixed announcements, completed Banked redemptions, and legacy records.
    reset_context_type: str = ""

    @property
    def key(self) -> str:
        return self.canonical_id or self.id

    @property
    def url(self) -> str:
        return f"https://x.com/{self.username}/status/{self.id}"


@dataclass(frozen=True)
class Batch:
    posts: list[Post]
    cursor: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Translation:
    text: str
    provider: str
    failed: bool = False
    # Older persisted translations had no language field and were always Japanese.
    target_language: str = "ja"

    def matches(self, provider: str, target_language: str) -> bool:
        """Check cache compatibility without treating unknown locales as English."""
        target = resolve_locale(target_language)
        return (
            target is not None
            and self.provider == provider
            and resolve_locale(self.target_language) == target
        )


class RouteRecord(TypedDict):
    channel_id: str
    kind: Literal["guild", "dm"]
    owner_id: str
    subscribed_at: float


class PendingDeliveryRecord(TypedDict):
    channel_id: str
    post_key: str
    status: Literal["pending"]
    attempts: int
    retry_at: float
    last_error: str | None
    message_id: str | None
    queued_at: float
    sent_at: float | None
    post: Post
    translation: Translation | None


class SourceStateRecord(TypedDict):
    initialized: bool | int
    cursor: str | None
    metadata: dict[str, str]
    baseline_at: float | None
    source_key: NotRequired[str]
    last_success_at: NotRequired[float | None]
    last_error: NotRequired[str | None]
