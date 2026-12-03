"""Meaning-based filtering reaches the outbox and localized Discord payloads."""

import json
import tempfile
import unittest
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from tibot.delivery import DiscordNotifier
from tibot.i18n import SUPPORTED_LANGUAGES, text
from tibot.models import Batch, Post, Translation
from tibot.reset_context import post_analysis
from tibot.routes import Routes
from tibot.state import State, matches_post

START = datetime(2026, 12, 3, tzinfo=UTC).timestamp()


def post(identifier, offset, body, **kwargs):
    return Post(identifier, body, datetime.fromtimestamp(START + offset, UTC).isoformat(), **kwargs)


def ingest(state, posts, now, keywords=("reset",)):
    if isinstance(state, Routes):
        return state.ingest_routes("source", Batch(posts), keywords, now=now)
    return state.ingest("source", "10", Batch(posts), keywords, now=now)


class ResetPipelineTests(unittest.TestCase):
    def test_unrelated_default_keyword_is_filtered_but_custom_keywords_stay_literal(self):
        unrelated = post("100", 10, "The password reset is done.")
        self.assertFalse(matches_post(unrelated, ("reset",)))
        self.assertFalse(matches_post(unrelated, ("RESET", "billing")))
        self.assertTrue(matches_post(unrelated, ("password",)))
        self.assertTrue(matches_post(unrelated, ("reset", "password")))
        for body in ("Is the reset done?", "There is no global reset today."):
            self.assertTrue(matches_post(post("100", 10, body), ("reset",)))

    def test_usage_effect_without_reset_word_enters_outbox_once(self):
        for state_type in (State, Routes):
            with self.subTest(state_type=state_type), tempfile.TemporaryDirectory() as directory:
                state = state_type(Path(directory))
                if isinstance(state, Routes):
                    state.enable("10", "guild", "20", now=START)
                ingest(state, [], START)
                usage = post("100", 10, "Everyone's Codex allowance is back to 100%.")
                unrelated = post("200", 20, "The password reset is done.")
                self.assertEqual(ingest(state, [usage, unrelated], START + 30), 1)
                pending = state.pending("10", now=START + 30)
                self.assertEqual([row["post"].id for row in pending], ["100"])
                self.assertEqual(post_analysis(pending[0]["post"]).reset_type, "global")
                state.sent("10", "100", "999", now=START + 31)
                self.assertEqual(ingest(state, [usage, unrelated], START + 40), 0)
                self.assertEqual(state.source("source")["baseline_at"], START)
                state.close()

    def test_later_explanation_refreshes_pending_original_across_restart(self):
        for state_type in (State, Routes):
            with self.subTest(state_type=state_type), tempfile.TemporaryDirectory() as directory:
                state = state_type(Path(directory))
                if isinstance(state, Routes):
                    state.enable("10", "guild", "20", now=START)
                ingest(state, [], START)
                original = post("100", 10, "The reset is done.")
                self.assertEqual(ingest(state, [original], START + 20), 1)
                translation = json.dumps(asdict(Translation("完了", "mymemory")))
                with state.db:
                    state.db.execute(
                        "UPDATE deliveries SET translation_json=? WHERE post_key='100'",
                        (translation,),
                    )
                state.close()
                state = state_type(Path(directory))
                explanation = post(
                    "200",
                    30,
                    "A banked reset has been added to everyone's account.",
                    reply_to_id="100",
                )
                self.assertEqual(ingest(state, [explanation], START + 40), 1)
                pending = {row["post"].id: row for row in state.pending("10", now=START + 40)}
                self.assertEqual(post_analysis(pending["100"]["post"]).reset_type, "banked")
                self.assertEqual(pending["100"]["post"].reset_context_id, "200")
                self.assertEqual(pending["100"]["translation"].text, "完了")
                state.sent("10", "100", "999", now=START + 41)
                stored = state.db.execute(
                    "SELECT post_json FROM deliveries WHERE post_key='100'"
                ).fetchone()[0]
                unrelated = post(
                    "300", 50, "We will reset usage limits tomorrow.", reply_to_id="100"
                )
                ingest(state, [unrelated], START + 60)
                self.assertEqual(
                    state.db.execute(
                        "SELECT post_json FROM deliveries WHERE post_key='100'"
                    ).fetchone()[0],
                    stored,
                )
                state.close()

    def test_later_explanation_does_not_replay_baseline_or_unqueued_original(self):
        with tempfile.TemporaryDirectory() as directory:
            state = State(Path(directory))
            old = post("100", -10, "Hi. It is done.")
            ingest(state, [old], START)
            explanation = post(
                "200", 10, "Usage limits have been reset for all Codex users.", reply_to_id="100"
            )
            self.assertEqual(ingest(state, [explanation], START + 20), 1)
            self.assertEqual(
                [row["post"].id for row in state.pending("10", now=START + 20)], ["200"]
            )
            state.close()

    def test_explanation_refreshes_latest_queued_edit_via_observed_original_id(self):
        for state_type in (State, Routes):
            with self.subTest(state_type=state_type), tempfile.TemporaryDirectory() as directory:
                state = state_type(Path(directory))
                if isinstance(state, Routes):
                    state.enable("10", "guild", "20", now=START)
                ingest(state, [], START)
                original = post("100", 10, "The reset is done.")
                edited = post("150", 20, "The reset is fully done.", canonical_id="100")
                ingest(state, [original], START + 15)
                ingest(state, [edited], START + 25)
                explanation = post(
                    "200",
                    30,
                    "A banked reset has been added to everyone's account.",
                    reply_to_id="100",
                )
                ingest(state, [explanation], START + 40)
                queued = next(
                    row for row in state.pending("10", now=START + 40) if row["post_key"] == "100"
                )
                self.assertEqual(queued["post"].id, "150")
                self.assertEqual(queued["post"].text, edited.text)
                self.assertEqual(queued["post"].reset_context_id, "200")
                self.assertEqual(post_analysis(queued["post"]).reset_type, "banked")
                state.close()

    def test_filtered_newer_edit_withdraws_obsolete_pending_alert(self):
        for state_type in (State, Routes):
            with self.subTest(state_type=state_type), tempfile.TemporaryDirectory() as directory:
                state = state_type(Path(directory))
                if isinstance(state, Routes):
                    state.enable("10", "guild", "20", now=START)
                ingest(state, [], START)
                original = post("100", 10, "The reset is done.")
                ingest(state, [original], START + 15)
                with state.db:
                    state.db.execute(
                        "UPDATE deliveries SET translation_json=? WHERE post_key='100'",
                        (json.dumps(asdict(Translation("完了", "mymemory"))),),
                    )
                edited = post("150", 20, "The password reset is done.", canonical_id="100")
                self.assertEqual(ingest(state, [edited], START + 25), 0)
                self.assertEqual(state.pending("10", now=START + 25), [])
                stored = state.db.execute(
                    "SELECT post_json, translation_json FROM deliveries WHERE post_key='100'"
                ).fetchone()
                self.assertEqual(json.loads(stored["post_json"])["id"], "150")
                self.assertIsNone(stored["translation_json"])
                self.assertEqual(ingest(state, [original], START + 30), 0)
                self.assertEqual(state.pending("10", now=START + 30), [])
                state.close()

    def test_mechanisms_reach_all_localized_embeds_with_retained_mentions(self):
        config = SimpleNamespace(
            discord_bot_token="test-token",
            discord_channel_id="123456789012345678",
            mention_user_ids=("223456789012345678",),
            mention_role_ids=(),
            project_url="https://riyo.me",
            translation_provider="none",
        )
        notifier = DiscordNotifier(config, None)
        cases = (
            ("Everyone's Codex allowance is back to 100%.", "global", "completed"),
            ("We added one reset that you can save and use later.", "banked", "available"),
        )
        for language in SUPPORTED_LANGUAGES:
            for body, kind, phase in cases:
                with self.subTest(language=language, body=body):
                    payload = notifier.build_payload(
                        post("100", 10, body),
                        Translation("", "none", target_language=language),
                        language=language,
                        detected_at=START + 20,
                    )
                    embed = payload["embeds"][0]
                    fields = {field["name"]: field["value"] for field in embed["fields"]}
                    self.assertEqual(
                        fields[text("embed.reset_type", language)],
                        text("embed.reset_" + kind, language),
                    )
                    self.assertEqual(
                        fields[text("embed.reset_status", language)],
                        text("embed.status_" + phase, language),
                    )
                    self.assertEqual(payload["content"], "||<@223456789012345678>||")
                    self.assertEqual(payload["allowed_mentions"]["users"], ["223456789012345678"])
                    self.assertEqual(
                        fields[text("embed.post_time", language)].splitlines()[0],
                        f"<t:{int(START + 10)}:F>",
                    )
