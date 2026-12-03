"""Async polling and durable multi-destination delivery, without gateway dependency."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .config import Config
from .delivery import DeliveryError, DiscordNotifier
from .http import HttpClient, HttpError
from .i18n import normalize_locale
from .models import Post, Translation
from .retry import retry_seconds
from .routes import Routes
from .samples import latest_post
from .sources import SourceError, TrackerSource, XSource
from .translation import TranslationError, Translator

if TYPE_CHECKING:
    from .models import GhostJobRecord, PendingDeliveryRecord

LOG = logging.getLogger("tibot")
GHOST_DELETE_DELAY_SECONDS = 1
GHOST_PERMISSION_RETRY_SECONDS = 900
GHOST_SEND_MIN_RETRY_SECONDS = 2
GHOST_SEND_DEFAULT_RETRY_SECONDS = 5
GHOST_DELETE_MIN_RETRY_SECONDS = 5
GHOST_DELETE_DEFAULT_RETRY_SECONDS = 10


class MultiRunner:
    def __init__(
        self,
        config: Config,
        state: Routes,
        source: TrackerSource | XSource,
        translator: Translator,
        client: HttpClient,
    ) -> None:
        self.config, self.state, self.source = config, state, source
        self.translator, self.client = translator, client
        self.key = f"{config.source}:{config.username.casefold()}:gateway"
        self.next_poll = 0
        self.failures = 0
        self.http_lock = asyncio.Lock()
        self.translation_lock = asyncio.Lock()
        self.button_cache: OrderedDict[tuple[Post, str, str], Translation] = OrderedDict()

    def notifier(self, channel_id: str | int) -> DiscordNotifier:
        return DiscordNotifier(
            replace(
                self.config,
                discord_channel_id=str(channel_id),
                mention_user_ids=(),
                mention_role_ids=(),
            ),
            self.client,
        )

    def language_for(self, channel_id: str | int) -> str:
        return normalize_locale(
            self.state.language_for(channel_id, default=self.config.default_language)
        )

    def payload(
        self,
        channel_id: str | int,
        post: Post,
        translation: Translation,
        detected_at: float,
        *,
        language: str | None = None,
        sample: bool = False,
    ) -> dict[str, Any]:
        language = self.language_for(channel_id) if language is None else normalize_locale(language)
        # In failure mode the original is the primary embed, not a second card.
        if translation.failed:
            translation = Translation("", "none", target_language=language)
        result = self.notifier(channel_id).build_payload(
            post,
            translation,
            ping=False,
            detected_at=detected_at,
            language=language,
            sample=sample,
            interactive=True,
        )
        return result

    async def request(
        self,
        method: str,
        channel_id: str | int,
        payload: dict[str, Any] | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        notifier = self.notifier(channel_id)
        async with self.http_lock:
            # All REST requests use the existing rate-limit-aware HTTP client.
            return await asyncio.to_thread(
                notifier.request_message, method, payload=payload, message_id=message_id
            )

    async def send_embed(
        self,
        channel_id: str | int,
        post: Post,
        translation: Translation,
        detected_at: float,
        *,
        language: str | None = None,
        sample: bool = False,
    ) -> str:
        result = await self.request(
            "POST",
            channel_id,
            self.payload(
                channel_id, post, translation, detected_at, language=language, sample=sample
            ),
        )
        mid = result.get("id") if isinstance(result, dict) else None
        if not isinstance(mid, str) or not mid.isdigit():
            raise DeliveryError("Discord did not return a message ID")
        self.state.remember_notification(channel_id, mid, post)
        return mid

    async def translate_post(self, post: Post, language: str) -> Translation:
        language = normalize_locale(language)
        provider = self.config.translation_provider
        if language == "en" or provider == "none":
            return Translation("", "none", target_language=language)
        key = (post, provider, language)
        async with self.translation_lock:
            cached = self.button_cache.get(key)
            if cached is not None:
                self.button_cache.move_to_end(key)
                return cached
            shared = self.state.shared_translation(post, provider, target_language=language)
            if shared is not None and not shared.failed:
                return shared
            try:
                translated = await asyncio.to_thread(
                    self.translator.translate, post, target_language=language
                )
            except (HttpError, TranslationError):
                return Translation("", provider, failed=True, target_language=language)
            if translated.matches(provider, language) and not translated.failed:
                self.button_cache[key] = translated
                if len(self.button_cache) > 128:
                    self.button_cache.popitem(last=False)
            return translated

    async def latest_sample(self, language: str) -> tuple[Post, Translation]:
        # Fetch without advancing the live cursor or creating subscriptions.
        metadata = self.state.source(self.key)["metadata"]
        post = await asyncio.to_thread(latest_post, self.source, metadata)
        return post, await self.translate_post(post, language)

    async def _translation_for(self, item: PendingDeliveryRecord, language: str) -> Translation:
        provider = self.config.translation_provider
        if language == "en" or provider == "none":
            return Translation("", "none", target_language=language)

        # Cache entries are scoped to provider, target language and Chinese
        # script. Legacy entries deserialize as Japanese.
        cached = item["translation"]
        if cached and cached.matches(provider, language):
            return cached
        shared = self.state.shared_translation(item["post"], provider, target_language=language)
        if shared is not None:
            return shared
        try:
            return await asyncio.to_thread(
                self.translator.translate, item["post"], target_language=language
            )
        except (HttpError, TranslationError):
            return Translation("", provider, failed=True, target_language=language)

    async def drain(self) -> None:
        for route in self.state.all_routes():
            cid = route["channel_id"]
            for item in self.state.pending(cid):
                post = item["post"]
                language = self.language_for(cid)
                translation = await self._translation_for(item, language)
                # A slash command may have disabled the route during translation.
                if self.state.get_route(cid) != route:
                    break
                # Re-evaluate a language switch on the next pass, rather than
                # deliver a result selected before an awaited translation call.
                if self.language_for(cid) != language:
                    continue
                self.state.cache_translation(cid, post.key, translation)
                try:
                    mid = await self.send_embed(
                        cid, post, translation, item["queued_at"], language=language
                    )
                except (HttpError, DeliveryError) as exc:
                    if isinstance(exc, HttpError) and (
                        exc.status == 404 or (route["kind"] == "dm" and exc.status == 403)
                    ):
                        self.state.disable(cid)
                        LOG.warning(
                            "Removed unavailable destination %s; re-enable to receive new notifications.",
                            cid,
                        )
                    else:
                        self.state.delivery_failed(
                            cid, post.key, str(exc), retry_seconds(exc, item["attempts"])
                        )
                    break
                self.state.complete_alert(cid, post.key, mid)

    async def ghost_step(self) -> None:
        for job in self.state.ghosts():
            if job["phase"] == "ready":
                await self._send_ghost(job)
            else:
                await self._delete_ghost(job)

    async def _send_ghost(self, job: GhostJobRecord) -> None:
        cid, key = job["channel_id"], job["post_key"]
        route = self.state.get_route(cid)
        ids = (
            sorted(set(json.loads(job["users_json"])) & set(self.state.mention_ids(cid)))
            if route and route["kind"] == "guild"
            else []
        )
        if not ids:
            self.state.ghost_update(job, "done")
            return
        # Only configured individual IDs; no role or @everyone pings.
        payload = {
            "content": " ".join(f"<@{uid}>" for uid in ids),
            "allowed_mentions": {"parse": [], "users": ids, "roles": [], "replied_user": False},
            "nonce": hashlib.sha256(f"ghost:{cid}:{key}".encode()).hexdigest()[:24],
            "enforce_nonce": True,
        }
        self.state.ghost_update(job, "inflight")
        try:
            result = await self.request("POST", cid, payload)
            mid = result.get("id") if isinstance(result, dict) else None
            if not isinstance(mid, str) or not mid.isdigit():
                raise DeliveryError("Temporary ping ID missing")
        except (HttpError, DeliveryError) as exc:
            if isinstance(exc, HttpError) and exc.status == 429:
                delay = max(
                    GHOST_SEND_MIN_RETRY_SECONDS,
                    exc.retry_after or GHOST_SEND_DEFAULT_RETRY_SECONDS,
                )
                self.state.ghost_update(job, "ready", delay=delay)
            else:
                # Avoid repeated pings when the result of a request is ambiguous.
                self.state.ghost_update(job, "done")
                LOG.warning("Temporary ping unavailable for %s: %s", cid, exc)
            return
        self.state.ghost_update(job, "delete", message_id=mid, delay=GHOST_DELETE_DELAY_SECONDS)

    async def _delete_ghost(self, job: GhostJobRecord) -> None:
        cid = job["channel_id"]
        try:
            await self.request("DELETE", cid, message_id=job["message_id"])
        except HttpError as exc:
            if exc.status == 404:
                self.state.ghost_update(job, "done")
            elif exc.status in (401, 403):
                self.state.ghost_update(
                    job,
                    "delete",
                    message_id=job["message_id"],
                    delay=GHOST_PERMISSION_RETRY_SECONDS,
                )
                LOG.warning("Temporary message cleanup delayed for %s", cid)
            else:
                delay = max(
                    GHOST_DELETE_MIN_RETRY_SECONDS,
                    exc.retry_after or GHOST_DELETE_DEFAULT_RETRY_SECONDS,
                )
                self.state.ghost_update(job, "delete", message_id=job["message_id"], delay=delay)
        else:
            self.state.ghost_update(job, "done")

    async def tick(self) -> None:
        await self.ghost_step()
        if time.time() >= self.next_poll:
            prev = self.state.source(self.key)
            try:
                batch = await asyncio.to_thread(
                    self.source.fetch,
                    prev["cursor"],
                    prev["metadata"],
                    initial=not prev["initialized"],
                )
                self.state.ingest_routes(self.key, batch, self.config.keywords)
            except (HttpError, SourceError) as exc:
                self.state.source_failed(self.key, str(exc))
                self.next_poll = time.time() + retry_seconds(
                    exc, self.failures, minimum=self.config.poll_seconds
                )
                self.failures += 1
                LOG.warning("Source unavailable: %s", exc)
            else:
                self.next_poll = time.time() + self.config.poll_seconds
                self.failures = 0
        await self.drain()
        await self.ghost_step()
        self.heartbeat()

    def heartbeat(self, stopped: bool = False) -> None:
        self.state.heartbeat(
            {
                "source": self.config.source,
                "username": self.config.username,
                "source_key": self.key,
                "next_poll_at": self.next_poll,
                "destinations": len(self.state.all_routes()),
                "stopped": stopped,
            }
        )

    async def run(self) -> None:
        try:
            while True:
                await self.tick()
                await asyncio.sleep(1)
        finally:
            self.heartbeat(stopped=True)
