import json
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from tibot.config import Config
from tibot.http import HttpError
from tibot.models import Batch, Post, Translation
from tibot.multidelivery import MultiRunner
from tibot.routes import MAX_MENTIONS, Routes

CHANNEL = "123456789012345678"
DM = "223456789012345678"
USER = "323456789012345678"
OTHER = "423456789012345678"
GUILD = "523456789012345678"
MID = "623456789012345678"


def post(epoch, text="We will reset tomorrow.", id="100"):
    return Post(id, text, datetime.fromtimestamp(epoch, UTC).isoformat(), source="tracker")


class RoutesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.state = Routes(self.path)
        self.state.enable(CHANNEL, "guild", GUILD, now=100)
        self.state.enable(DM, "dm", USER, now=100)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: self.state.close())

    def test_fanout_baseline_duplicate_and_new_subscription(self):
        self.assertEqual(
            self.state.ingest_routes("key", Batch([post(100)], "100"), ("reset",), now=110), 0
        )
        self.state.enable(OTHER, "guild", GUILD, now=130)
        batch = Batch([post(120, id="200"), post(140, id="300"), post(150, "hello", "400")], "400")
        self.assertEqual(self.state.ingest_routes("key", batch, ("reset",), now=160), 5)
        self.assertEqual(self.state.ingest_routes("key", batch, ("reset",), now=170), 0)
        self.assertEqual(len(self.state.pending(CHANNEL)), 2)
        self.assertEqual(len(self.state.pending(DM)), 2)
        self.assertEqual(len(self.state.pending(OTHER)), 1)
        self.assertEqual(self.state.source("key")["cursor"], "400")

    def test_persist_dm_and_mention(self):
        self.state.add_mention(CHANNEL, USER)
        self.state.close()
        self.state = Routes(self.path)
        self.assertEqual(self.state.dm_route(USER)["channel_id"], DM)
        self.assertEqual(self.state.mention_ids(CHANNEL), [USER])
        self.state.remove_mention(CHANNEL, USER)
        self.assertEqual(self.state.mention_ids(CHANNEL), [])

    def test_only_guild_mentions_and_limit(self):
        with self.assertRaises(ValueError):
            self.state.add_mention(DM, USER)
        for i in range(MAX_MENTIONS):
            self.state.add_mention(CHANNEL, str(i))
        self.assertFalse(self.state.add_mention(CHANNEL, "0"))
        with self.assertRaises(ValueError):
            self.state.add_mention(CHANNEL, USER)

    def test_legacy_import_once(self):
        c = Config(discord_channel_id=CHANNEL, mention_user_ids=(USER,), mention_role_ids=(OTHER,))
        self.state.import_legacy(c, GUILD)
        self.assertEqual(self.state.mention_ids(CHANNEL), [USER])
        self.state.disable(CHANNEL)
        self.state.import_legacy(c, GUILD)
        self.assertIsNone(self.state.get_route(CHANNEL))

    def test_disable_cancels_pending_and_mentions_only_for_that_channel(self):
        self.state.ingest_routes("key", Batch([]), ("reset",), now=110)
        self.state.ingest_routes("key", Batch([post(120, id="200")]), ("reset",), now=130)
        self.state.add_mention(CHANNEL, USER)
        self.state.disable(CHANNEL)
        self.assertEqual(self.state.pending(CHANNEL), [])
        self.assertEqual(self.state.mention_ids(CHANNEL), [])
        self.assertIsNone(self.state.get_route(CHANNEL))
        self.assertEqual(len(self.state.pending(DM)), 1)
        self.assertEqual(self.state.dm_route(USER)["channel_id"], DM)

    def test_legacy_temporary_jobs_are_retired_without_losing_subscriptions_or_alerts(self):
        self.state.add_mention(CHANNEL, USER)
        self.state.ingest_routes("key", Batch([]), ("reset",), now=110)
        self.state.ingest_routes("key", Batch([post(120, id="200")], "200"), ("reset",), now=130)
        self.state.db.executescript("""
            CREATE TABLE IF NOT EXISTS ghost_jobs (
                channel_id TEXT NOT NULL,
                post_key TEXT NOT NULL,
                users_json TEXT NOT NULL,
                phase TEXT NOT NULL,
                message_id TEXT,
                due REAL NOT NULL,
                PRIMARY KEY(channel_id, post_key)
            );
        """)
        with self.state.db:
            self.state.db.executemany(
                "INSERT INTO ghost_jobs VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (CHANNEL, phase, json.dumps([USER]), phase, message_id, 0)
                    for phase, message_id in (("ready", None), ("inflight", None), ("delete", MID))
                ],
            )
        self.state.close()
        self.state = Routes(self.path)
        self.assertEqual(self.state.db.execute("SELECT COUNT(*) FROM ghost_jobs").fetchone()[0], 0)
        self.assertEqual(self.state.mention_ids(CHANNEL), [USER])
        self.assertEqual(self.state.get_route(CHANNEL)["owner_id"], GUILD)
        self.assertEqual(self.state.dm_route(USER)["channel_id"], DM)
        self.assertEqual([p["post_key"] for p in self.state.pending(CHANNEL)], ["200"])
        self.assertEqual([p["post_key"] for p in self.state.pending(DM)], ["200"])
        self.assertEqual(self.state.source("key")["cursor"], "200")

    def test_old_translation_json_is_only_reused_as_japanese(self):
        self.state.ingest_routes("key", Batch([]), ("reset",), now=110)
        value = post(120, id="200")
        self.state.ingest_routes("key", Batch([value]), ("reset",), now=130)
        legacy = json.dumps({"text": "日本語", "provider": "mymemory", "failed": False})
        with self.state.db:
            self.state.db.execute(
                "UPDATE deliveries SET translation_json=? WHERE channel_id=?", (legacy, CHANNEL)
            )
        self.assertEqual(self.state.pending(CHANNEL)[0]["translation"].target_language, "ja")
        self.assertEqual(
            self.state.shared_translation(value, "mymemory", target_language="ja").text, "日本語"
        )
        self.assertIsNone(self.state.shared_translation(value, "mymemory", target_language="ko"))
        self.assertIsNone(self.state.shared_translation(value, "mymemory", target_language="zh-CN"))
        self.assertIsNone(self.state.shared_translation(value, "mymemory", target_language="zh-TW"))
        self.assertIsNone(self.state.shared_translation(value, "deepl", target_language="ja"))


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Routes(Path(self.tmp.name))
        self.state.enable(CHANNEL, "guild", GUILD, now=100)
        self.state.enable(DM, "dm", USER, now=100)
        self.state.add_mention(CHANNEL, USER)
        self.state.ingest_routes("key", Batch([]), ("reset",), now=110)
        self.state.ingest_routes("key", Batch([post(120, id="200")]), ("reset",), now=130)
        self.translator = Mock()
        self.translator.translate.return_value = Translation("明日リセットします。", "mymemory")
        self.http = Mock()
        self.http.request_json.return_value = {"id": MID}
        self.runner = MultiRunner(Config(), self.state, None, self.translator, self.http)

    async def asyncTearDown(self):
        self.state.close()
        self.tmp.cleanup()

    async def test_guild_alert_retains_spoiler_mentions_and_dm_has_no_mentions(self):
        self.state.add_mention(CHANNEL, OTHER)
        await self.runner.drain()
        self.translator.translate.assert_not_called()
        self.assertEqual(self.http.request_json.call_count, 2)
        for call in self.http.request_json.call_args_list:
            self.assertEqual(call.args[0], "POST")
            payload = call.kwargs["json_body"]
            self.assertIn("<t:120:F>", payload["embeds"][0]["fields"][0]["value"])
            self.assertIn("<t:130:R>", payload["embeds"][0]["fields"][1]["value"])
            self.assertIn("timestamp", payload["embeds"][0])
            self.assertEqual(payload["embeds"][0]["title"], "Reset-related post")
            self.assertEqual(len(payload["embeds"]), 1)
        bodies = {
            call.args[1].split("/")[-2]: call.kwargs["json_body"]
            for call in self.http.request_json.call_args_list
        }
        self.assertEqual(bodies[CHANNEL]["content"], f"||<@{USER}> <@{OTHER}>||")
        self.assertEqual(
            bodies[CHANNEL]["allowed_mentions"],
            {"parse": [], "users": [USER, OTHER], "roles": [], "replied_user": False},
        )
        self.assertNotIn("content", bodies[DM])
        self.assertEqual(bodies[DM]["allowed_mentions"]["users"], [])
        self.assertEqual(self.state.pending(CHANNEL), [])
        self.assertEqual(self.state.pending(DM), [])
        await self.runner.drain()
        self.assertEqual(self.http.request_json.call_count, 2)

    async def test_sample_nonce_is_unique_and_post_survives_restart(self):
        value = post(120, id="200")
        translation = Translation("", "none", target_language="en")
        live = self.runner.payload(CHANNEL, value, translation, 130)
        sample = self.runner.payload(CHANNEL, value, translation, 130, sample=True)
        other = self.runner.payload(CHANNEL, value, translation, 130, sample=True)
        self.assertNotEqual(live["nonce"], sample["nonce"])
        self.assertNotEqual(sample["nonce"], other["nonce"])
        await self.runner.send_embed(CHANNEL, value, translation, 130, sample=True)
        self.state.close()
        self.state = Routes(Path(self.tmp.name))
        self.assertEqual(self.state.notification_post(CHANNEL, MID), value)
        self.assertIsNone(self.state.notification_post(DM, MID))

    async def test_japanese_channel_and_dm_share_one_translation(self):
        self.state.set_channel_language(CHANNEL, "ja")
        self.state.set_user_language(USER, "ja")
        await self.runner.drain()
        self.assertEqual(self.translator.translate.call_count, 1)
        self.assertEqual(self.http.request_json.call_count, 2)
        for call in self.http.request_json.call_args_list:
            payload = call.kwargs["json_body"]
            self.assertEqual(len(payload["embeds"]), 2)
            self.assertIn("日本語訳", payload["embeds"][0]["description"])
            self.assertEqual(payload["embeds"][1]["description"], "We will reset tomorrow.")

    async def test_fanout_uses_each_target_and_shares_only_same_target_cache(self):
        traditional = "723456789012345678"
        english = "823456789012345678"
        korean_copy = "923456789012345678"
        self.state.set_channel_language(CHANNEL, "ja")
        self.state.set_user_language(USER, "ko")
        for cid, language in (
            (OTHER, "zh-CN"),
            (traditional, "zh-TW"),
            (english, "en"),
            (korean_copy, "ko"),
        ):
            self.state.enable(cid, "guild", GUILD, now=100)
            self.state.set_channel_language(cid, language)
        self.state.ingest_routes("key", Batch([post(120, id="200")]), ("reset",), now=140)
        translations = {
            "ja": "明日リセットします。",
            "ko": "내일 초기화합니다.",
            "zh-CN": "我们明天重置。",
            "zh-TW": "我們明天重設。",
        }

        def translate(value, target_language="ja"):
            return Translation(
                translations[target_language], "mymemory", target_language=target_language
            )

        self.translator.translate.side_effect = translate
        await self.runner.drain()
        self.assertEqual(self.translator.translate.call_count, 4)
        self.assertEqual(
            {call.kwargs["target_language"] for call in self.translator.translate.call_args_list},
            set(translations),
        )
        bodies = {
            call.args[1].split("/")[-2]: call.kwargs["json_body"]
            for call in self.http.request_json.call_args_list
        }
        self.assertEqual(len(bodies), 6)
        for cid, language in (
            (CHANNEL, "ja"),
            (DM, "ko"),
            (OTHER, "zh-CN"),
            (traditional, "zh-TW"),
            (korean_copy, "ko"),
        ):
            with self.subTest(cid=cid, language=language):
                self.assertEqual(len(bodies[cid]["embeds"]), 2)
                self.assertIn(translations[language], bodies[cid]["embeds"][0]["description"])
                for other_language, other_text in translations.items():
                    if language != other_language:
                        self.assertNotIn(other_text, str(bodies[cid]))
        self.assertEqual(len(bodies[english]["embeds"]), 1)
        self.assertIn("We will reset tomorrow.", bodies[english]["embeds"][0]["description"])

    async def test_switch_from_cached_japanese_to_korean_requests_new_target(self):
        self.state.cache_translation(CHANNEL, "200", Translation("日本語のキャッシュ", "mymemory"))
        self.state.set_channel_language(CHANNEL, "ko")
        self.translator.translate.return_value = Translation(
            "내일 초기화합니다.", "mymemory", target_language="ko"
        )
        await self.runner.drain()
        self.translator.translate.assert_called_once_with(post(120, id="200"), target_language="ko")
        payload = self.http.request_json.call_args_list[0].kwargs["json_body"]
        self.assertIn("내일 초기화", payload["embeds"][0]["description"])
        self.assertNotIn("日本語のキャッシュ", str(payload))

    async def test_channel_language_does_not_change_personal_dm_language(self):
        self.state.set_channel_language(CHANNEL, "ja")
        await self.runner.drain()
        self.assertEqual(self.translator.translate.call_count, 1)
        bodies = {
            call.args[1].split("/")[-2]: call.kwargs["json_body"]
            for call in self.http.request_json.call_args_list
        }
        self.assertEqual(bodies[CHANNEL]["embeds"][0]["title"], "リセット関連の投稿")
        self.assertEqual(len(bodies[CHANNEL]["embeds"]), 2)
        self.assertEqual(bodies[DM]["embeds"][0]["title"], "Reset-related post")
        self.assertEqual(len(bodies[DM]["embeds"]), 1)
        self.assertNotIn("明日リセット", str(bodies[DM]))

    async def test_english_ignores_existing_japanese_translation_cache(self):
        self.state.cache_translation(
            CHANNEL, "200", Translation("明日リセットします。", "mymemory")
        )
        self.state.cache_translation(DM, "200", Translation("明日リセットします。", "mymemory"))
        await self.runner.drain()
        self.translator.translate.assert_not_called()
        for call in self.http.request_json.call_args_list:
            payload = call.kwargs["json_body"]
            self.assertEqual(len(payload["embeds"]), 1)
            self.assertNotIn("明日リセット", str(payload))

    async def test_switch_to_japanese_ignores_original_only_cache(self):
        self.state.cache_translation(CHANNEL, "200", Translation("", "none"))
        self.state.cache_translation(DM, "200", Translation("", "none"))
        self.state.set_channel_language(CHANNEL, "ja")
        self.state.set_user_language(USER, "ja")
        await self.runner.drain()
        self.assertEqual(self.translator.translate.call_count, 1)
        for call in self.http.request_json.call_args_list:
            self.assertIn("明日リセット", call.kwargs["json_body"]["embeds"][0]["description"])

    async def test_japanese_respects_disabled_translation_and_ignores_old_cache(self):
        self.state.set_channel_language(CHANNEL, "ja")
        self.state.cache_translation(
            CHANNEL, "200", Translation("明日リセットします。", "mymemory")
        )
        self.runner.config = replace(self.runner.config, translation_provider="none")
        await self.runner.drain()
        self.translator.translate.assert_not_called()
        payload = self.http.request_json.call_args_list[0].kwargs["json_body"]
        self.assertEqual(len(payload["embeds"]), 1)
        self.assertIn("原文", payload["embeds"][0]["description"])
        self.assertNotIn("明日リセット", str(payload))

    async def test_language_switch_during_translation_waits_for_next_pass(self):
        self.state.set_channel_language(CHANNEL, "ja")

        async def run_inline(func, *args, **kwargs):
            if func == self.translator.translate:
                self.state.set_channel_language(CHANNEL, "en")
            return func(*args, **kwargs)

        with patch("tibot.multidelivery.asyncio.to_thread", new=run_inline):
            await self.runner.drain()
        self.assertEqual(len(self.state.pending(CHANNEL)), 1)
        self.assertEqual(self.state.pending(DM), [])
        self.assertEqual(self.http.request_json.call_count, 1)
        await self.runner.drain()
        self.assertEqual(self.state.pending(CHANNEL), [])
        self.assertEqual(self.translator.translate.call_count, 1)
        payload = self.http.request_json.call_args.kwargs["json_body"]
        self.assertEqual(payload["embeds"][0]["title"], "Reset-related post")
        self.assertEqual(len(payload["embeds"]), 1)

    async def test_sample_language_override_is_independent_of_route(self):
        self.state.set_channel_language(CHANNEL, "ja")
        payload = self.runner.payload(
            CHANNEL, post(120), Translation("日本語", "demo"), 130, language="en"
        )
        self.assertEqual(payload["embeds"][0]["title"], "Reset-related post")
        self.assertEqual(len(payload["embeds"]), 1)

    async def test_unsubscribe_during_translation_removes_the_mention_from_the_alert(self):
        self.state.set_channel_language(CHANNEL, "ja")

        async def run_inline(func, *args, **kwargs):
            if func == self.translator.translate:
                self.state.remove_mention(CHANNEL, USER)
            return func(*args, **kwargs)

        with patch("tibot.multidelivery.asyncio.to_thread", new=run_inline):
            await self.runner.drain()
        self.assertEqual(self.http.request_json.call_count, 2)
        channel = self.http.request_json.call_args_list[0].kwargs["json_body"]
        self.assertNotIn("content", channel)
        self.assertEqual(channel["allowed_mentions"]["users"], [])
        self.assertEqual(self.state.pending(CHANNEL), [])

    async def test_explicit_mentions_are_limited_to_current_guild_subscribers(self):
        self.state.add_mention(CHANNEL, OTHER)
        requested = (USER, OTHER, "923456789012345678")
        self.state.remove_mention(CHANNEL, USER)
        await self.runner.send_embed(
            CHANNEL,
            post(120),
            Translation("", "none"),
            130,
            mention_user_ids=requested,
        )
        payload = self.http.request_json.call_args.kwargs["json_body"]
        self.assertEqual(payload["content"], f"||<@{OTHER}>||")
        self.assertEqual(payload["allowed_mentions"]["users"], [OTHER])
        self.assertEqual(payload["allowed_mentions"]["roles"], [])

        await self.runner.send_embed(
            DM, post(120), Translation("", "none"), 130, mention_user_ids=requested
        )
        payload = self.http.request_json.call_args.kwargs["json_body"]
        self.assertNotIn("content", payload)
        self.assertEqual(payload["allowed_mentions"]["users"], [])

    async def test_default_sample_does_not_ping_registered_channel_members(self):
        await self.runner.send_embed(CHANNEL, post(120), Translation("", "none"), 130, sample=True)
        payload = self.http.request_json.call_args.kwargs["json_body"]
        self.assertEqual(payload["embeds"][0]["title"], "Latest post sample")
        self.assertNotIn("content", payload)
        self.assertEqual(payload["allowed_mentions"]["users"], [])

    async def test_fallback_original_and_embed_limits(self):
        self.state.set_channel_language(CHANNEL, "ja")
        long = post(120, "😀 reset " * 5000, "200")
        payload = self.runner.payload(CHANNEL, long, Translation("", "mymemory", failed=True), 130)
        self.assertEqual(len(payload["embeds"]), 1)
        self.assertIn("原文", payload["embeds"][0]["description"])
        self.runner.payload(CHANNEL, long, Translation("翻訳😀" * 5000, "mymemory"), 130)

    async def test_dm_forbidden_does_not_block_guild(self):
        self.http.request_json.side_effect = [{"id": MID}, HttpError(403, "Discord")]
        await self.runner.drain()
        self.assertIsNone(self.state.dm_route(USER))
        self.assertEqual(self.state.pending(CHANNEL), [])
        channel = self.http.request_json.call_args_list[0].kwargs["json_body"]
        self.assertEqual(channel["content"], f"||<@{USER}>||")
        self.assertEqual(channel["allowed_mentions"]["users"], [USER])

    async def test_sent_alert_is_not_replayed_or_deleted_after_restart(self):
        await self.runner.drain()
        self.state.close()
        self.state = Routes(Path(self.tmp.name))
        self.runner = MultiRunner(Config(), self.state, None, self.translator, self.http)
        self.http.request_json.reset_mock()
        await self.runner.drain()
        self.http.request_json.assert_not_called()
        self.assertEqual(self.state.mention_ids(CHANNEL), [USER])

    async def test_rate_limited_alert_retries_with_same_nonce_and_current_mentions(self):
        self.state.disable(DM)
        self.state.add_mention(CHANNEL, OTHER)
        self.http.request_json.side_effect = [HttpError(429, "Discord", retry_after=2), {"id": MID}]
        await self.runner.drain()
        self.assertEqual(self.http.request_json.call_count, 1)
        first = self.http.request_json.call_args.kwargs["json_body"]
        self.assertEqual(first["allowed_mentions"]["users"], [USER, OTHER])
        self.assertGreater(self.state.next_delivery(CHANNEL), time.time())
        self.state.remove_mention(CHANNEL, USER)
        with self.state.db:
            self.state.db.execute("UPDATE deliveries SET retry_at=0")
            self.state.db.execute("UPDATE delivery_limits SET not_before=0")
        await self.runner.drain()
        self.assertEqual(self.http.request_json.call_count, 2)
        second = self.http.request_json.call_args.kwargs["json_body"]
        self.assertEqual(second["nonce"], first["nonce"])
        self.assertTrue(second["enforce_nonce"])
        self.assertEqual(second["content"], f"||<@{OTHER}>||")
        self.assertEqual(second["allowed_mentions"]["users"], [OTHER])
        self.assertEqual(self.state.pending(CHANNEL), [])
        await self.runner.drain()
        self.assertEqual(self.http.request_json.call_count, 2)
        self.assertTrue(
            all(call.args[0] == "POST" for call in self.http.request_json.call_args_list)
        )

    async def test_unknown_send_result_keeps_the_whole_alert_pending_across_restart(self):
        self.state.disable(DM)
        self.http.request_json.side_effect = [{}, {"id": MID}]
        await self.runner.drain()
        first = self.http.request_json.call_args.kwargs["json_body"]
        self.state.close()
        self.state = Routes(Path(self.tmp.name))
        self.runner = MultiRunner(Config(), self.state, None, self.translator, self.http)
        with self.state.db:
            self.state.db.execute("UPDATE deliveries SET retry_at=0")
            self.state.db.execute("UPDATE delivery_limits SET not_before=0")
        pending = self.state.pending(CHANNEL)
        self.assertEqual([item["post_key"] for item in pending], ["200"])
        self.assertEqual(pending[0]["attempts"], 1)
        await self.runner.drain()
        self.assertEqual(self.http.request_json.call_count, 2)
        second = self.http.request_json.call_args.kwargs["json_body"]
        self.assertEqual(second["nonce"], first["nonce"])
        self.assertEqual(second["content"], f"||<@{USER}>||")
        self.assertEqual(second["embeds"], first["embeds"])
        self.assertEqual(self.state.pending(CHANNEL), [])


if __name__ == "__main__":
    unittest.main()
