"""Behavioral tests for baseline, durable outbox, and restart semantics."""

import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from tibot.models import Batch, Post, Translation
from tibot.state import State, matches, process_lock, read_status

START = datetime(2026, 12, 2, tzinfo=UTC).timestamp()
CHANNEL = "123456789012345678"
SOURCE = f"tracker:thsottiaux:{CHANNEL}"


def post(post_id: str, offset: float, text: str = "A reset is planned", **kwargs) -> Post:
    date = datetime.fromtimestamp(START + offset, UTC).isoformat().replace("+00:00", "Z")
    return Post(post_id, text, date, **kwargs)


class StateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.state = State(self.directory)

    def tearDown(self):
        self.state.close()
        self.temp.cleanup()

    def baseline(self, posts=(), *, cursor="100"):
        return self.state.ingest(SOURCE, CHANNEL, Batch(list(posts), cursor), ("reset",), now=START)

    def restart(self):
        self.state.close()
        self.state = State(self.directory)

    def test_keyword_rule_is_case_insensitive_literal_substring(self):
        for text in ("RESET is live", "Resetting tomorrow", "resets", "presets"):
            with self.subTest(text=text):
                self.assertTrue(matches(text, ("reset",)))
        self.assertTrue(matches("日本語のリセット告知", ("reset", "リセット")))
        self.assertFalse(matches("No announcement today", ("reset",)))
        self.assertFalse(matches("Anything", ("",)))

    def test_first_success_baselines_existing_matches_without_queuing(self):
        self.assertEqual(self.baseline([post("100", -5), post("99", -10, "A new feature")]), 0)
        self.assertEqual(self.state.pending(CHANNEL, now=START), [])
        source = self.state.source(SOURCE)
        self.assertTrue(source["initialized"])
        self.assertEqual(source["cursor"], "100")
        self.assertEqual(source["baseline_at"], START)

    def test_empty_first_fetch_still_baselines_and_new_post_is_queued(self):
        self.baseline([], cursor=None)
        queued = self.state.ingest(
            SOURCE, CHANNEL, Batch([post("200", 10)], "200"), ("reset",), now=START + 60
        )
        self.assertEqual(queued, 1)
        self.assertEqual(
            [x["post"].id for x in self.state.pending(CHANNEL, now=START + 60)], ["200"]
        )

    def test_sent_post_stays_deduplicated_after_restart(self):
        self.baseline()
        batch = Batch([post("200", 10)], "200", {"x_user_id": "42"})
        self.assertEqual(self.state.ingest(SOURCE, CHANNEL, batch, ("reset",), now=START + 60), 1)
        self.state.sent(CHANNEL, "200", "998877665544332211", now=START + 61)
        self.restart()
        self.assertEqual(self.state.ingest(SOURCE, CHANNEL, batch, ("reset",), now=START + 120), 0)
        self.assertEqual(self.state.pending(CHANNEL, now=START + 120), [])
        self.assertEqual(self.state.source(SOURCE)["metadata"], {"x_user_id": "42"})

    def test_late_tracker_post_can_have_lower_id_than_latest_cursor(self):
        self.baseline()
        self.state.ingest(
            SOURCE, CHANNEL, Batch([post("300", 30)], "300"), ("reset",), now=START + 60
        )
        self.state.sent(CHANNEL, "300", "message-300", now=START + 61)
        queued = self.state.ingest(
            SOURCE,
            CHANNEL,
            Batch([post("200", 20), post("300", 30)], "300"),
            ("reset",),
            now=START + 120,
        )
        self.assertEqual(queued, 1)
        self.assertEqual(
            [x["post"].id for x in self.state.pending(CHANNEL, now=START + 120)], ["200"]
        )
        self.assertEqual(self.state.source(SOURCE)["cursor"], "300")

    def test_late_post_created_before_baseline_is_suppressed(self):
        self.baseline()
        queued = self.state.ingest(
            SOURCE, CHANNEL, Batch([post("90", -30)], "100"), ("reset",), now=START + 60
        )
        self.assertEqual(queued, 0)
        self.assertEqual(self.state.pending(CHANNEL, now=START + 60), [])

    def test_partial_ingest_failure_rolls_back_queue_and_cursor_together(self):
        self.baseline()
        malformed = Post("300", "reset", "not-a-timestamp")
        with self.assertRaises(ValueError):
            self.state.ingest(
                SOURCE,
                CHANNEL,
                Batch([post("200", 10), malformed], "300"),
                ("reset",),
                now=START + 60,
            )
        self.assertEqual(self.state.source(SOURCE)["cursor"], "100")
        self.assertEqual(self.state.pending(CHANNEL, now=START + 60), [])

    def test_failed_delivery_persists_translation_and_retry_deadline(self):
        self.baseline()
        self.state.ingest(
            SOURCE, CHANNEL, Batch([post("200", 10)], "200"), ("reset",), now=START + 60
        )
        translation = Translation("リセットが予定されています。", "deepl")
        self.state.cache_translation(CHANNEL, "200", translation)
        self.state.delivery_failed(CHANNEL, "200", "Discord: HTTP 503", 120, now=START + 61)
        self.restart()
        self.assertEqual(self.state.pending(CHANNEL, now=START + 180), [])
        pending = self.state.pending(CHANNEL, now=START + 181)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["translation"], translation)
        self.assertEqual(pending[0]["attempts"], 1)
        self.assertEqual(pending[0]["last_error"], "Discord: HTTP 503")
        self.state.sent(CHANNEL, "200", "123456789012345679", now=START + 182)
        self.assertEqual(self.state.pending(CHANNEL, now=START + 183), [])

    def test_pending_edit_replaces_text_and_invalidates_old_translation(self):
        self.baseline()
        original = post("200", 10, "reset tomorrow", canonical_id="200")
        revised = post("250", 20, "reset next week", canonical_id="200")
        self.state.ingest(SOURCE, CHANNEL, Batch([original], "200"), ("reset",), now=START + 60)
        self.state.cache_translation(CHANNEL, "200", Translation("明日リセット", "deepl"))
        self.assertEqual(
            self.state.ingest(
                SOURCE, CHANNEL, Batch([revised], "250"), ("reset",), now=START + 120
            ),
            0,
        )
        pending = self.state.pending(CHANNEL, now=START + 120)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["post"].id, "250")
        self.assertEqual(pending[0]["post"].text, "reset next week")
        self.assertIsNone(pending[0]["translation"])
        self.state.sent(CHANNEL, "200", "sent-edit", now=START + 121)
        self.state.ingest(
            SOURCE,
            CHANNEL,
            Batch([post("280", 30, "reset next month", canonical_id="200")], "280"),
            ("reset",),
            now=START + 180,
        )
        self.assertEqual(self.state.pending(CHANNEL, now=START + 180), [])

    def test_channel_deduplication_does_not_hide_other_channel_deliveries(self):
        other_channel = "223456789012345678"
        other_source = f"tracker:thsottiaux:{other_channel}"
        self.baseline()
        self.state.ingest(other_source, other_channel, Batch([], "100"), ("reset",), now=START)
        batch = Batch([post("200", 10)], "200")
        self.state.ingest(SOURCE, CHANNEL, batch, ("reset",), now=START + 60)
        self.state.ingest(other_source, other_channel, batch, ("reset",), now=START + 60)
        self.state.sent(CHANNEL, "200", "sent-first", now=START + 61)
        self.assertEqual(self.state.pending(CHANNEL, now=START + 62), [])
        self.assertEqual(len(self.state.pending(other_channel, now=START + 62)), 1)

    def test_failed_initial_fetch_can_recover_with_a_real_baseline(self):
        self.state.source_failed(SOURCE, "temporary source error")
        self.assertFalse(self.state.source(SOURCE)["initialized"])
        self.baseline([post("100", -10)])
        source = self.state.source(SOURCE)
        self.assertEqual(source["baseline_at"], START)
        self.assertIsNone(source["last_error"])
        self.assertEqual(
            self.state.ingest(
                SOURCE, CHANNEL, Batch([post("200", 10)], "200"), ("reset",), now=START + 60
            ),
            1,
        )

    def test_status_separates_loop_liveness_and_source_failure(self):
        self.baseline()
        self.state.source_failed(SOURCE, "temporary source error")
        self.state.heartbeat(
            {"source_key": SOURCE, "channel_id": CHANNEL, "stopped": False}, now=START
        )
        fresh = read_status(self.directory, now=START + 20)
        self.assertTrue(fresh["running"])
        self.assertEqual(fresh["source_health"]["last_error"], "temporary source error")
        self.assertFalse(read_status(self.directory, now=START + 301)["running"])
        self.state.heartbeat(
            {"source_key": SOURCE, "channel_id": CHANNEL, "stopped": True}, now=START + 400
        )
        self.assertFalse(read_status(self.directory, now=START + 401)["running"])

    def test_status_closes_read_only_connection_on_returns_and_failure(self):
        real_connect = sqlite3.connect
        opened = []

        def record_connection(*args, **kwargs):
            connection = real_connect(*args, **kwargs)
            opened.append(connection)
            return connection

        for scenario in ("no_heartbeat", "recorded", "malformed"):
            with self.subTest(scenario=scenario):
                if scenario != "no_heartbeat":
                    self.state.heartbeat({"channel_id": CHANNEL}, now=START)
                if scenario == "malformed":
                    with self.state.db:
                        self.state.db.execute("UPDATE runtime SET details=?", ("{invalid",))
                with patch("tibot.state.sqlite3.connect", side_effect=record_connection):
                    if scenario == "malformed":
                        with self.assertRaises(json.JSONDecodeError):
                            read_status(self.directory, now=START)
                    else:
                        status = read_status(self.directory, now=START)
                        self.assertEqual(status["running"], scenario == "recorded")
                with self.assertRaisesRegex(sqlite3.ProgrammingError, "closed"):
                    opened[-1].execute("SELECT 1")

        self.assertEqual(len(opened), 3)

    def test_process_lock_rejects_second_instance_then_releases(self):
        with process_lock(self.directory):
            with self.assertRaisesRegex(RuntimeError, "Another tracker process"):
                with process_lock(self.directory):
                    self.fail("A second process lock must not be acquired")
        with process_lock(self.directory):
            pass


if __name__ == "__main__":
    unittest.main()
