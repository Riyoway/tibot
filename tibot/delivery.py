"""Bounded, mention-safe Discord REST notifications."""

from __future__ import annotations

import hashlib
import re
import time
from datetime import UTC, datetime
from typing import Any

from .config import Config
from .http import HttpClient
from .i18n import normalize_locale, resolve_locale
from .i18n import text as localize
from .models import Post, Translation
from .reset_context import post_analysis
from .reset_types import ResetAnalysis, ResetType


class DeliveryError(RuntimeError):
    """A sanitized Discord response or configuration error."""


_SNOWFLAKE = re.compile(r"^[0-9]{1,20}$")
_USERNAME = re.compile(r"^[A-Za-z0-9_]{1,15}$")
MAX_MESSAGE_UNITS = 2000
MAX_EMBED_UNITS = 6000
MAX_MENTIONS_PER_KIND = 100
ORIGINAL_EXCERPT_UNITS = 2600
TRANSLATED_EXCERPT_UNITS = 2850
DETECTION_METADATA_RESERVE_UNITS = 200
EMBED_COLOR = 0x5865F2
SAMPLE_COLOR = 0x747F8D
RESET_COLORS: dict[ResetType, int] = {
    "global": EMBED_COLOR,
    "banked": 0x9B59B6,
    "mixed": 0x1ABC9C,
    "unknown": SAMPLE_COLOR,
}
TRANSLATE_CUSTOM_ID = "tibot:translate:v1"


def utf16_length(text: str) -> int:
    """Count Discord's conservative UTF-16 character budget, including emoji."""
    return sum(2 if ord(char) > 0xFFFF else 1 for char in text)


def _truncate(text: str, limit: int, language: str = "en") -> str:
    if utf16_length(text) <= limit:
        return text
    omission = localize("embed.omission", language)
    budget = limit - utf16_length(omission)
    result: list[str] = []
    used = 0
    for char in text:
        width = 2 if ord(char) > 0xFFFF else 1
        if used + width > budget:
            break
        result.append(char)
        used += width
    # A trailing Markdown escape must not consume the omission marker.
    return "".join(result).rstrip("\\") + omission


def escape_remote_text(text: str) -> str:
    """Render source/model text literally; only our own links/mentions are active."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(
        "\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char
        for char in text
        if char in "\n\t" or ord(char) >= 0x20
    )
    # Prevent fake mention/link formatting, including Discord autolinks.
    text = text.replace("@", "@\u200b").replace("<", "＜").replace(">", "＞")
    text = re.sub(r"(?i)\b(?:https?|ftp)://", lambda m: m[0].replace("://", ":\u200b//"), text)
    return re.sub(r"([\\`*_~|\[\]()#!])", r"\\\1", text)


def _post_timestamp(value: str, language: str) -> tuple[str, str | None]:
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Timezone missing")
        epoch = int(stamp.timestamp())
        return f"<t:{epoch}:F>\n<t:{epoch}:R>", stamp.astimezone(UTC).isoformat()
    except (TypeError, ValueError, OverflowError, AttributeError):
        return localize("embed.time_unavailable", language), None


def _notification_fields(
    post: Post,
    language: str,
    detected_at: float | None,
    *,
    analysis: ResetAnalysis,
    sample: bool = False,
) -> tuple[list[dict[str, Any]], str | None]:
    """Build source and time metadata in its established display order."""

    def message(key: str) -> str:
        return localize("embed." + key, language)

    is_demo = post.source == "demo"
    posted_time, timestamp = _post_timestamp(post.created_at, language)
    fields: list[dict[str, Any]] = [
        {
            "name": message("test_time") if is_demo else message("post_time"),
            "value": posted_time,
            "inline": True,
        }
    ]
    if detected_at is not None:
        epoch = int(detected_at)
        fields.append(
            {
                "name": message("sampled_time" if sample else "detected_time"),
                "value": f"<t:{epoch}:F>\n<t:{epoch}:R>",
                "inline": True,
            }
        )
    fields.append(
        {
            "name": message("reset_type"),
            "value": message("reset_" + analysis.reset_type),
            "inline": True,
        }
    )
    updates = list(dict.fromkeys((signal.reset_type, signal.phase) for signal in analysis.signals))
    if len(updates) == 1 and updates[0][1] != "unknown":
        fields.append(
            {
                "name": message("reset_status"),
                "value": message("status_" + updates[0][1]),
                "inline": True,
            }
        )
    elif len(updates) > 1:
        fields.append(
            {
                "name": message("reset_updates"),
                "value": "\n".join(
                    f"{message('reset_' + kind)}｜{message('status_' + phase)}"
                    for kind, phase in updates
                ),
            }
        )
    if post.reset_context_id:
        fields.append(
            {
                "name": message("reset_context"),
                "value": f"[{message('linked_announcement')}]"
                f"(https://x.com/{post.username}/status/{post.reset_context_id})",
            }
        )
    if post.is_reply:
        fields.append({"name": message("post_type"), "value": message("reply"), "inline": True})
    if is_demo:
        fields.append({"name": message("test_field"), "value": message("test_notice")})
    if post.source == "tracker":
        fields.append({"name": message("source"), "value": message("feed_credit")})
    return fields, timestamp


def _notification_text(
    post: Post, translation: Translation, language: str, detected_at: float | None
) -> tuple[str, str]:
    """Render bounded original and translated text without changing its meaning."""

    def message(key: str) -> str:
        return localize("embed." + key, language)

    reserve = DETECTION_METADATA_RESERVE_UNITS if detected_at is not None else 0
    original = _truncate(
        escape_remote_text(post.text.strip()), ORIGINAL_EXCERPT_UNITS - reserve, language
    ) or message("empty_post")
    if translation.provider == "none" and not translation.failed:
        description = f"**{message('original')}**\n{original}"
    elif translation.failed:
        description = f"**{message('translation_failed')}**\n{message('translation_failure_hint')}"
    else:
        translated = _truncate(
            escape_remote_text(translation.text.strip()),
            TRANSLATED_EXCERPT_UNITS - reserve,
            language,
        )
        if not translated:
            raise DeliveryError("Translation is empty.")
        description = f"**{message('translation_heading')}**\n{translated}"
    return description, original


def _embed_units(embeds: list[dict[str, Any]]) -> int:
    return sum(
        utf16_length(embed.get("title", ""))
        + utf16_length(embed.get("description", ""))
        + utf16_length(embed.get("footer", {}).get("text", ""))
        + utf16_length(embed.get("author", {}).get("name", ""))
        + sum(
            utf16_length(field["name"]) + utf16_length(field["value"])
            for field in embed.get("fields", [])
        )
        for embed in embeds
    )


class DiscordNotifier:
    def __init__(self, config: Config, client: HttpClient) -> None:
        self.config = config
        self.client = client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bot {self.config.discord_bot_token}",
            "Content-Type": "application/json",
            "User-Agent": f"DiscordBot ({self.config.project_url}, 1.0.0)",
        }

    def _channel_id(self) -> str:
        channel_id = self.config.discord_channel_id
        if not isinstance(channel_id, str) or not _SNOWFLAKE.fullmatch(channel_id):
            raise DeliveryError("Discord channel ID is invalid.")
        return channel_id

    def request_message(
        self,
        method: str,
        *,
        payload: dict[str, Any] | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        """Call a message endpoint with this destination's URL and bot credentials."""
        url = f"https://discord.com/api/v10/channels/{self._channel_id()}/messages"
        if message_id:
            url += f"/{message_id}"
        return self.client.request_json(method, url, headers=self._headers(), json_body=payload)

    def build_payload(
        self,
        post: Post,
        translation: Translation,
        *,
        ping: bool = True,
        detected_at: float | None = None,
        language: str | None = None,
        sample: bool = False,
        interactive: bool = False,
    ) -> dict[str, Any]:
        channel_id = self._channel_id()
        language = normalize_locale(
            language if language is not None else getattr(self.config, "default_language", "en")
        )
        # The original post is retained. A translation from another target
        # language or Chinese script must never be shown under this locale's label.
        if language == "en" or resolve_locale(translation.target_language) != language:
            translation = Translation("", "none", target_language=language)

        def message(key: str) -> str:
            return localize("embed." + key, language)

        is_demo = post.source == "demo"
        if not _USERNAME.fullmatch(post.username) or not _SNOWFLAKE.fullmatch(post.id):
            raise DeliveryError("Post identity is invalid; refusing to create a misleading link.")
        if post.reset_context_id and not _SNOWFLAKE.fullmatch(post.reset_context_id):
            raise DeliveryError("Post context identity is invalid.")

        user_ids = list(dict.fromkeys(self.config.mention_user_ids)) if ping else []
        role_ids = list(dict.fromkeys(self.config.mention_role_ids)) if ping else []
        if (
            len(user_ids) > MAX_MENTIONS_PER_KIND
            or len(role_ids) > MAX_MENTIONS_PER_KIND
            or any(
                not isinstance(value, str) or not _SNOWFLAKE.fullmatch(value)
                for value in user_ids + role_ids
            )
        ):
            raise DeliveryError("Discord mention IDs are invalid.")
        mentions = [f"<@{value}>" for value in user_ids] + [f"<@&{value}>" for value in role_ids]
        content = "||" + " ".join(mentions) + "||" if mentions else ""
        if utf16_length(content) > MAX_MESSAGE_UNITS:
            raise DeliveryError("Too many Discord mentions for one notification.")

        # Classification uses the original text, never translation or feed labels.
        analysis = post_analysis(post)
        reset_type = analysis.reset_type
        color = SAMPLE_COLOR if is_demo or sample else RESET_COLORS[reset_type]
        if sample:
            title_key = "sample_title"
        elif is_demo:
            title_key = "test_title"
        elif reset_type != "unknown":
            title_key = reset_type + "_title"
        elif {signal.phase for signal in analysis.signals} == {"completed"}:
            title_key = "completed_title"
        else:
            title_key = "post_title"
        fields, timestamp = _notification_fields(
            post,
            language,
            detected_at,
            analysis=analysis,
            sample=sample,
        )
        description, original = _notification_text(post, translation, language, detected_at)

        primary: dict[str, Any] = {
            "title": message(title_key),
            "description": description,
            "color": color,
            "fields": fields,
            "footer": {"text": "tibot"},
        }
        if not is_demo:
            primary["url"] = post.url
            primary["author"] = {
                "name": f"Tibo (@{post.username})"
                if post.username.casefold() == "thsottiaux"
                else f"@{post.username}",
                "url": f"https://x.com/{post.username}",
            }
        if timestamp:
            primary["timestamp"] = timestamp
        embeds = [primary]
        if translation.provider != "none" or translation.failed:
            embeds.append({"title": message("original"), "description": original, "color": color})
        # Preserve event/context metadata and shorten excerpts when a post
        # contains several distinct reset actions. Count emoji as UTF-16 units.
        excess = _embed_units(embeds) - MAX_EMBED_UNITS
        for embed in reversed(embeds):
            if excess <= 0:
                break
            units = utf16_length(embed["description"])
            reduction = min(excess, max(0, units - 200))
            if reduction:
                embed["description"] = _truncate(embed["description"], units - reduction, language)
                excess = _embed_units(embeds) - MAX_EMBED_UNITS
        if _embed_units(embeds) > MAX_EMBED_UNITS:
            raise DeliveryError("Notification exceeds Discord's embed budget.")

        payload = {
            "allowed_mentions": {
                "parse": [],
                "users": user_ids,
                "roles": role_ids,
                "replied_user": False,
            },
            "embeds": embeds,
            "nonce": hashlib.sha256(
                (
                    f"sample:{channel_id}:{time.time_ns()}"
                    if sample
                    else f"{channel_id}:{post.key}"
                ).encode()
            ).hexdigest()[:24],
            "enforce_nonce": True,
        }
        if content:
            payload["content"] = content
        if not is_demo:
            buttons = [{"type": 2, "style": 5, "label": message("read_on_x"), "url": post.url}]
            if interactive and self.config.translation_provider != "none":
                buttons.append(
                    {
                        "type": 2,
                        "style": 2,
                        "label": message("translate_button"),
                        "custom_id": TRANSLATE_CUSTOM_ID,
                    }
                )
            payload["components"] = [{"type": 1, "components": buttons}]
        return payload

    def send(
        self,
        post: Post,
        translation: Translation,
        *,
        ping: bool = True,
        language: str | None = None,
        sample: bool = False,
        detected_at: float | None = None,
    ) -> str:
        result = self.request_message(
            "POST",
            payload=self.build_payload(
                post,
                translation,
                ping=ping,
                language=language,
                sample=sample,
                detected_at=detected_at,
            ),
        )
        message_id = result.get("id") if isinstance(result, dict) else None
        if not isinstance(message_id, str) or not _SNOWFLAKE.fullmatch(message_id):
            raise DeliveryError(
                "Discord did not return a valid message ID; delivery may have succeeded."
            )
        return message_id

    def check_access(self) -> dict[str, str]:
        """Read-only identity/channel check; channel permissions remain enforced on send."""
        user = self.client.request_json(
            "GET", "https://discord.com/api/v10/users/@me", headers=self._headers()
        )
        if not isinstance(user, dict) or user.get("bot") is not True:
            raise DeliveryError("The configured Discord token is not a bot token.")
        channel = self.client.request_json(
            "GET",
            f"https://discord.com/api/v10/channels/{self._channel_id()}",
            headers=self._headers(),
        )
        if not isinstance(channel, dict) or str(channel.get("id", "")) != self._channel_id():
            raise DeliveryError("Discord channel could not be verified.")
        return {"bot_id": str(user.get("id", "")), "channel_id": self._channel_id()}
