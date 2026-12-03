"""Polling loop with a durable notification outbox."""

from __future__ import annotations

import logging
import time
from threading import Event

from .config import Config
from .delivery import DeliveryError, DiscordNotifier
from .http import HttpError
from .i18n import normalize_locale
from .models import Translation
from .retry import retry_seconds as retry_seconds
from .sources import SourceError, TrackerSource, XSource
from .state import State
from .translation import TranslationError, Translator

LOG = logging.getLogger("tibot")


class Runner:
    def __init__(
        self,
        config: Config,
        state: State,
        source: TrackerSource | XSource,
        translator: Translator,
        notifier: DiscordNotifier,
    ) -> None:
        self.config = config
        self.state = state
        self.source = source
        self.translator = translator
        self.notifier = notifier
        self.next_poll = 0.0
        self.source_failures = 0

    def heartbeat(self, *, stopped: bool = False) -> None:
        self.state.heartbeat(
            {
                "source": self.config.source,
                "username": self.config.username,
                "channel_id": self.config.discord_channel_id,
                "source_key": self.config.source_key,
                "next_poll_at": self.next_poll,
                "stopped": stopped,
            }
        )

    def drain(self) -> int:
        sent = 0
        for item in self.state.pending(self.config.discord_channel_id):
            post = item["post"]
            provider = self.config.translation_provider
            language = normalize_locale(self.config.default_language)
            if language == "en" or provider == "none":
                translation = Translation("", "none", target_language=language)
            else:
                cached = item["translation"]
                translation = cached if cached and cached.matches(provider, language) else None
            if translation is None:
                try:
                    translation = self.translator.translate(post, target_language=language)
                except (TranslationError, HttpError) as exc:
                    # A translation outage must not suppress the reset alert.
                    LOG.warning("Translation unavailable for post %s (%s)", post.id, str(exc))
                    translation = Translation("", provider, failed=True, target_language=language)
            self.state.cache_translation(self.config.discord_channel_id, post.key, translation)
            try:
                message_id = self.notifier.send(post, translation)
            except (HttpError, DeliveryError) as exc:
                delay = retry_seconds(exc, item["attempts"])
                self.state.delivery_failed(
                    self.config.discord_channel_id, post.key, str(exc), delay
                )
                LOG.warning(
                    "Discord delivery pending for post %s (%s); retry in %.0fs",
                    post.id,
                    str(exc),
                    delay,
                )
                # Avoid repeated credential errors or exhausting one channel's bucket.
                break
            self.state.sent(self.config.discord_channel_id, post.key, message_id)
            LOG.info("Notified post %s", post.id)
            sent += 1
        return sent

    def step(self) -> None:
        self.heartbeat()
        self.drain()
        now = time.time()
        if now >= self.next_poll:
            previous = self.state.source(self.config.source_key)
            try:
                batch = self.source.fetch(
                    previous["cursor"], previous["metadata"], initial=not previous["initialized"]
                )
                count = self.state.ingest(
                    self.config.source_key,
                    self.config.discord_channel_id,
                    batch,
                    self.config.keywords,
                )
            except (HttpError, SourceError) as exc:
                delay = retry_seconds(exc, self.source_failures, minimum=self.config.poll_seconds)
                self.source_failures += 1
                self.state.source_failed(self.config.source_key, str(exc))
                self.next_poll = time.time() + delay
                LOG.warning("Source check failed (%s); retry in %.0fs", str(exc), delay)
            else:
                self.source_failures = 0
                self.next_poll = time.time() + self.config.poll_seconds
                if not previous["initialized"]:
                    LOG.info(
                        "Baseline saved; existing posts will not be sent. Watching @%s.",
                        self.config.username,
                    )
                elif count:
                    LOG.info("Queued %s new matching post(s)", count)
                self.drain()
        self.heartbeat()

    def run(self, stop_event: Event) -> None:
        try:
            while not stop_event.is_set():
                self.step()
                pending_at = self.state.next_delivery(self.config.discord_channel_id)
                wake_at = (
                    min(self.next_poll, pending_at) if pending_at is not None else self.next_poll
                )
                # Keep status live during long rate-limit backoffs and stop promptly.
                while not stop_event.is_set():
                    wait = max(0, wake_at - time.time())
                    if wait <= 0:
                        break
                    stop_event.wait(min(30, wait))
                    self.heartbeat()
        finally:
            self.heartbeat(stopped=True)
