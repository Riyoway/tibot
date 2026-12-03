"""Integration tests using real SQLite and isolated source/service fakes."""

import tempfile
import unittest
from collections import deque
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from tibot.app import Runner, retry_seconds
from tibot.config import Config
from tibot.delivery import DeliveryError
from tibot.http import HttpError
from tibot.models import Batch, Post, Translation
from tibot.sources import SourceError
from tibot.state import State, read_status
from tibot.translation import TranslationError

START = datetime(2026, 12, 2, tzinfo=UTC).timestamp()
CHANNEL = "123456789012345678"


def post(post_id, offset, text="Reset tomorrow", **kwargs):
    timestamp = datetime.fromtimestamp(START + offset, UTC).isoformat().replace("+00:00", "Z")
    return Post(str(post_id), text, timestamp, **kwargs)


class FakeSource:
    def __init__(self, *results):
        self.results = deque(results)
        self.calls = []

    def fetch(self, cursor, metadata, *, initial=False):
        self.calls.append((cursor, dict(metadata), initial))
        if not self.results:
            raise AssertionError("Unexpected source fetch")
        result = self.results.popleft()
        if isinstance(result, Exception):
            raise result
        return result


class FakeTranslator:
    def __init__(self, *results):
        self.results = deque(results)
        self.calls = []
        self.target_languages = []

    def translate(self, value, target_language="ja"):
        self.calls.append(value)
        self.target_languages.append(target_language)
        if self.results:
            result = self.results.popleft()
            if isinstance(result, Exception):
                raise result
            return result
        return Translation("Translated: " + value.text, "deepl", target_language=target_language)


class FakeNotifier:
    def __init__(self, *failures):
        self.failures = deque(failures)
        self.attempts = []
        self.messages = []

    def send(self, value, translation):
        self.attempts.append((value, translation))
        if self.failures:
            raise self.failures.popleft()
        self.messages.append((value, translation))
        return str(900000000000000000 + len(self.messages))


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.now = START
        self.clock = patch("tibot.app.time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.jitter = patch("tibot.retry.random.uniform", return_value=0)
        self.jitter.start()
        self.state = State(self.directory)
        self.config = Config(
            discord_channel_id=CHANNEL,
            data_dir=self.directory,
            default_language="ja",
            translation_provider="deepl",
        )

    def tearDown(self):
        self.state.close()
        self.jitter.stop()
        self.clock.stop()
        self.temp.cleanup()

    def runner(self, source, translator=None, notifier=None):
        translator = translator if translator is not None else FakeTranslator()
        notifier = notifier if notifier is not None else FakeNotifier()
        return Runner(self.config, self.state, source, translator, notifier)

    def test_baseline_then_matching_new_post_and_restart_deduplication(self):
        original = post(200, 10, "RESET is coming", is_reply=True)
        source = FakeSource(
            Batch([post(100, -10)], "100"), Batch([original, post(201, 11, "A new feature")], "201")
        )
        runner = self.runner(source)
        runner.step()
        self.assertEqual(runner.notifier.messages, [])
        self.assertEqual(runner.translator.calls, [])
        self.now += 60
        runner.step()
        self.assertEqual([x[0].id for x in runner.notifier.messages], ["200"])
        self.assertTrue(runner.notifier.messages[0][0].is_reply)
        self.assertEqual(source.calls, [(None, {}, True), ("100", {}, False)])
        self.state.close()
        self.state = State(self.directory)
        restarted = self.runner(FakeSource(Batch([original], "201")))
        self.now += 60
        restarted.step()
        self.assertEqual(restarted.notifier.messages, [])
        self.assertEqual(read_status(self.directory)["deliveries"]["sent"], 1)

    def test_english_default_skips_translation_in_legacy_runner(self):
        self.config = replace(self.config, default_language="en")
        runner = self.runner(FakeSource(Batch([], "100"), Batch([post(200, 10)], "200")))
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(runner.translator.calls, [])
        self.assertEqual(len(runner.notifier.messages), 1)
        self.assertEqual(runner.notifier.messages[0][1].provider, "none")

    def test_legacy_runner_requests_the_configured_language(self):
        self.config = replace(self.config, default_language="ko")
        runner = self.runner(FakeSource(Batch([], "100"), Batch([post(200, 10)], "200")))
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(runner.translator.target_languages, ["ko"])
        self.assertEqual(runner.notifier.messages[0][1].target_language, "ko")

    def test_source_failure_preserves_committed_cursor_and_metadata(self):
        runner = self.runner(
            FakeSource(
                Batch([], "100", {"x_user_id": "42"}), SourceError("temporary source outage")
            )
        )
        runner.step()
        self.now += 60
        runner.step()
        saved = self.state.source(self.config.source_key)
        self.assertEqual(saved["cursor"], "100")
        self.assertEqual(saved["metadata"], {"x_user_id": "42"})
        self.assertIn("source outage", saved["last_error"])
        self.assertGreater(runner.next_poll, self.now)

    def test_pending_delivery_drains_even_while_source_is_down(self):
        self.state.ingest(
            self.config.source_key, CHANNEL, Batch([], "100"), self.config.keywords, now=START
        )
        queued = post(200, 10)
        self.state.ingest(
            self.config.source_key,
            CHANNEL,
            Batch([queued], "200"),
            self.config.keywords,
            now=START + 20,
        )
        self.now = START + 60
        runner = self.runner(FakeSource(SourceError("source is offline")))
        runner.step()
        self.assertEqual([x[0].id for x in runner.notifier.messages], ["200"])
        self.assertEqual(self.state.pending(CHANNEL), [])
        self.assertEqual(self.state.source(self.config.source_key)["cursor"], "200")
        self.assertIn("offline", self.state.source(self.config.source_key)["last_error"])

    def test_discord_failure_survives_restart_and_reuses_translation(self):
        value = post(200, 10)
        source = FakeSource(Batch([], "100"), Batch([value], "200"))
        notifier = FakeNotifier(HttpError(503, "Discord"))
        runner = self.runner(source, notifier=notifier)
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(notifier.messages, [])
        self.assertEqual(len(notifier.attempts), 1)
        self.assertEqual(len(runner.translator.calls), 1)
        self.assertEqual(self.state.source(self.config.source_key)["cursor"], "200")
        pending = self.state.pending(CHANNEL, now=self.now + 1000)
        self.assertEqual(pending[0]["attempts"], 1)
        retry_at = pending[0]["retry_at"]
        self.assertEqual(self.state.pending(CHANNEL, now=retry_at - 1), [])
        self.state.close()
        self.state = State(self.directory)
        restarted = self.runner(FakeSource(Batch([value], "200")))
        self.now = retry_at + 1
        restarted.step()
        self.assertEqual(len(restarted.notifier.messages), 1)
        self.assertEqual(restarted.translator.calls, [])
        self.assertEqual(self.state.pending(CHANNEL), [])

    def test_translation_failure_sends_original_with_failed_translation_marker(self):
        value = post(200, 10, "No reset today")
        translator = FakeTranslator(TranslationError("translation unavailable"))
        runner = self.runner(
            FakeSource(Batch([], "100"), Batch([value], "200")), translator=translator
        )
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(len(runner.notifier.messages), 1)
        delivered_post, translation = runner.notifier.messages[0]
        self.assertEqual(delivered_post.text, "No reset today")
        self.assertTrue(translation.failed)
        # Failure wording is rendered by the notification's locale catalog.
        self.assertEqual(translation.text, "")
        self.assertEqual(translation.provider, "deepl")
        self.assertEqual(read_status(self.directory)["deliveries"]["sent"], 1)

    def test_malformed_discord_success_keeps_delivery_pending_instead_of_crashing(self):
        value = post(200, 10)
        notifier = FakeNotifier(
            DeliveryError("Discord returned no valid message ID; delivery may have succeeded.")
        )
        runner = self.runner(FakeSource(Batch([], "100"), Batch([value], "200")), notifier=notifier)
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(notifier.messages, [])
        self.assertEqual(len(notifier.attempts), 1)
        pending = self.state.pending(CHANNEL, now=self.now + 1000)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["post"].id, "200")
        self.assertEqual(pending[0]["attempts"], 1)
        self.assertIn("delivery may have succeeded", pending[0]["last_error"])
        self.assertGreater(pending[0]["retry_at"], self.now)

    def test_channel_backoff_defers_other_posts_and_survives_restart(self):
        first = post(200, 10)
        second = post(201, 11)
        notifier = FakeNotifier(HttpError(403, "Discord"))
        runner = self.runner(
            FakeSource(Batch([], "100"), Batch([first, second], "201")), notifier=notifier
        )
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(len(notifier.attempts), 1)
        self.assertEqual(self.state.pending(CHANNEL), [])
        resume_at = self.state.next_delivery(CHANNEL)
        self.assertGreaterEqual(resume_at, self.now + 900)
        # A second loop iteration must not bypass the channel-wide gate by
        # attempting the next post whose own retry_at would otherwise be zero.
        runner.step()
        self.assertEqual(len(notifier.attempts), 1)
        self.state.close()
        self.state = State(self.directory)
        restarted = self.runner(FakeSource(Batch([first, second], "201"), Batch([], "201")))
        self.now += 60
        restarted.step()
        self.assertEqual(restarted.notifier.attempts, [])
        self.assertEqual(restarted.translator.calls, [])
        self.assertEqual(self.state.next_delivery(CHANNEL), resume_at)
        self.now = resume_at + 1
        restarted.step()
        self.assertEqual([x[0].id for x in restarted.notifier.messages], ["200", "201"])
        self.assertEqual([x.id for x in restarted.translator.calls], ["201"])
        self.assertEqual(read_status(self.directory)["deliveries"]["sent"], 2)

    def test_initial_source_outage_then_recovery_sets_baseline_and_new_alerts(self):
        runner = self.runner(
            FakeSource(
                SourceError("offline on first attempt"),
                Batch([post(100, -10)], "100"),
                Batch([post(200, 70)], "200"),
            )
        )
        runner.step()
        self.assertFalse(self.state.source(self.config.source_key)["initialized"])
        self.now += 60
        runner.step()
        self.assertEqual(runner.notifier.messages, [])
        self.assertEqual(self.state.source(self.config.source_key)["baseline_at"], self.now)
        self.now += 60
        runner.step()
        self.assertEqual([x[0].id for x in runner.notifier.messages], ["200"])
        self.assertEqual([call[2] for call in runner.source.calls], [True, True, False])

    def test_rate_limited_pending_edit_delivers_latest_text_once(self):
        original = post(200, 10, "reset tomorrow", canonical_id="200")
        edited = post(250, 70, "reset next week", canonical_id="200")
        notifier = FakeNotifier(HttpError(429, "Discord", retry_after=300))
        runner = self.runner(
            FakeSource(
                Batch([], "100"),
                Batch([original], "200"),
                Batch([edited], "250"),
                Batch([edited], "250"),
            ),
            notifier=notifier,
        )
        runner.step()
        self.now += 60
        runner.step()
        self.assertEqual(len(notifier.attempts), 1)
        self.now += 60
        runner.step()
        self.assertEqual(len(notifier.attempts), 1)
        pending = self.state.pending(CHANNEL, now=self.now + 1000)
        self.assertEqual(pending[0]["post"].id, "250")
        self.assertIsNone(pending[0]["translation"])
        self.now = pending[0]["retry_at"] + 1
        runner.step()
        self.assertEqual(len(notifier.messages), 1)
        self.assertEqual(notifier.messages[0][0].text, "reset next week")
        self.assertEqual(
            [p.text for p in runner.translator.calls], ["reset tomorrow", "reset next week"]
        )
        self.assertEqual(read_status(self.directory)["deliveries"]["sent"], 1)

    def test_retry_delay_honors_remote_retry_after_without_sleeping(self):
        self.assertGreaterEqual(retry_seconds(HttpError(429, "Discord", retry_after=600), 0), 600)
        self.assertGreaterEqual(retry_seconds(HttpError(401, "Discord"), 0), 900)
        self.assertGreater(
            retry_seconds(SourceError("down"), 2), retry_seconds(SourceError("down"), 0)
        )


if __name__ == "__main__":
    unittest.main()
