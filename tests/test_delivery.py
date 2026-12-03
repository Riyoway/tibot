import unittest
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

from tibot.delivery import SAMPLE_COLOR, DeliveryError, DiscordNotifier, utf16_length
from tibot.i18n import SUPPORTED_LANGUAGES, text
from tibot.models import Post, Translation


def config(**updates):
    values = dict(
        discord_bot_token="test-token",
        discord_channel_id="123456789012345678",
        mention_user_ids=("223456789012345678",),
        mention_role_ids=("323456789012345678",),
        project_url="https://riyo.me",
        translation_provider="mymemory",
    )
    values.update(updates)
    return SimpleNamespace(**values)


class FakeHTTP:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request_json(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.post = Post("2111222333444555666", "We will reset tomorrow.", "2026-12-02T16:00:00Z")
        self.translation = Translation("明日リセットします。", "deepl")

    def test_original_only_notification_has_no_translation_warning_or_duplicate(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
            self.post, Translation("", "none")
        )
        self.assertEqual(len(payload["embeds"]), 1)
        self.assertIn(self.post.text, payload["embeds"][0]["description"])
        self.assertNotIn("翻訳", payload["embeds"][0]["description"])
        self.assertIn("223456789012345678", payload["content"])

    def test_default_english_ignores_a_cached_japanese_translation(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(self.post, self.translation)
        self.assertEqual(len(payload["embeds"]), 1)
        self.assertEqual(payload["embeds"][0]["title"], "Reset-related post")
        self.assertEqual(payload["embeds"][0]["description"], "**Original**\n" + self.post.text)
        self.assertNotIn(self.translation.text, str(payload))
        self.assertEqual(payload["embeds"][0]["fields"][0]["name"], "Posted")

    def test_reset_types_are_visible_in_every_supported_language(self):
        cases = (
            ("global", "Global reset tomorrow around 4pm PST."),
            ("banked", "Banked reset is online"),
            ("mixed", "Full reset within the hour plus one additional banked reset"),
            ("unknown", "Tomorrow we reset again"),
        )
        colors = set()
        for language in SUPPORTED_LANGUAGES:
            for kind, original in cases:
                with self.subTest(language=language, kind=kind):
                    payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
                        replace(self.post, text=original),
                        Translation("", "none", target_language=language),
                        language=language,
                        detected_at=1234567890,
                    )
                    embed = payload["embeds"][0]
                    title_key = "post_title" if kind == "unknown" else kind + "_title"
                    self.assertEqual(embed["title"], text("embed." + title_key, language))
                    category = next(
                        field
                        for field in embed["fields"]
                        if field["name"] == text("embed.reset_type", language)
                    )
                    self.assertEqual(category["value"], text("embed.reset_" + kind, language))
                    self.assertEqual(embed["url"], self.post.url)
                    self.assertEqual(embed["fields"][0]["name"], text("embed.post_time", language))
                    self.assertEqual(
                        embed["fields"][1]["name"], text("embed.detected_time", language)
                    )
                    self.assertEqual(
                        payload["content"], "||<@223456789012345678> <@&323456789012345678>||"
                    )
                    colors.add(embed["color"])
        self.assertEqual(len(colors), 4)

    def test_generic_completion_has_its_own_title_and_separate_type_and_status(self):
        original = "My dot just confirmed that the reset is done"
        for language in SUPPORTED_LANGUAGES:
            with self.subTest(language=language):
                payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
                    replace(self.post, text=original),
                    Translation("", "none", target_language=language),
                    language=language,
                )
                embed = payload["embeds"][0]
                fields = {field["name"]: field["value"] for field in embed["fields"]}
                self.assertEqual(embed["title"], text("embed.completed_title", language))
                self.assertEqual(
                    fields[text("embed.reset_type", language)],
                    text("embed.reset_unknown", language),
                )
                self.assertEqual(
                    fields[text("embed.reset_status", language)],
                    text("embed.status_completed", language),
                )
                self.assertIn(original, embed["description"])
                self.assertEqual(embed["url"], self.post.url)

    def test_typed_completion_keeps_type_title_and_sample_title(self):
        for sample, title in ((False, "Global reset"), (True, "Latest post sample")):
            with self.subTest(sample=sample):
                payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
                    replace(self.post, text="The global reset is done."),
                    Translation("", "none"),
                    sample=sample,
                    ping=False,
                )
                embed = payload["embeds"][0]
                fields = {field["name"]: field["value"] for field in embed["fields"]}
                self.assertEqual(embed["title"], title)
                self.assertEqual(fields["Reset type"], "Global · Automatic")
                self.assertEqual(fields["Status"], "Completed")
                self.assertNotIn("content", payload)

    def test_translated_completion_cannot_override_an_original_plan(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
            replace(self.post, text="Global reset tomorrow."),
            Translation("リセットは完了しました。", "mymemory", target_language="ja"),
            language="ja",
        )
        embed = payload["embeds"][0]
        self.assertEqual(embed["title"], "Global reset")
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertEqual(
            fields[text("embed.reset_status", "ja")], text("embed.status_announced", "ja")
        )

    def test_distinct_actions_keep_their_own_phases_in_all_locales(self):
        for language in ("en", "ja", "ko", "zh-CN", "zh-TW"):
            with self.subTest(language=language):
                embed = DiscordNotifier(config(), FakeHTTP()).build_payload(
                    replace(
                        self.post,
                        text="The global reset is done. One banked reset will be added tomorrow.",
                    ),
                    Translation("", "none"),
                    language=language,
                )["embeds"][0]
                fields = {field["name"]: field["value"] for field in embed["fields"]}
                updates = fields[text("embed.reset_updates", language)]
                self.assertIn(
                    text("embed.reset_global", language)
                    + "｜"
                    + text("embed.status_completed", language),
                    updates,
                )
                self.assertIn(
                    text("embed.reset_banked", language)
                    + "｜"
                    + text("embed.status_announced", language),
                    updates,
                )
                self.assertNotIn(text("embed.reset_status", language), fields)

    def test_banked_availability_and_linked_context_are_visible(self):
        embed = DiscordNotifier(config(), FakeHTTP()).build_payload(
            replace(
                self.post,
                text="All propagated.",
                reset_context_id="12345",
                reset_context_type="banked",
            ),
            Translation("", "none"),
            ping=False,
        )["embeds"][0]
        fields = {field["name"]: field["value"] for field in embed["fields"]}
        self.assertEqual(embed["title"], "Banked reset")
        self.assertEqual(fields["Status"], "Available to use")
        self.assertIn("https://x.com/thsottiaux/status/12345", fields["Context"])

    def test_multiple_events_and_context_fit_with_long_translation(self):
        for language in ("ja", "ko", "zh-CN", "zh-TW"):
            with self.subTest(language=language):
                payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
                    replace(
                        self.post,
                        text=(
                            "Global reset is done. Banked reset is available. Another global reset tomorrow. "
                            + "😀" * 5000
                        ),
                        reset_context_id="12345",
                        reset_context_type="global",
                        source="tracker",
                        is_reply=True,
                    ),
                    Translation("😀" * 5000, "mymemory", target_language=language),
                    language=language,
                    detected_at=1234567890,
                )
                from tibot.delivery import _embed_units

                self.assertLessEqual(_embed_units(payload["embeds"]), 6000)

    def test_translation_cannot_change_reset_category(self):
        for original, expected in (
            ("Banked reset is online", "banked"),
            ("My dot just confirmed that the reset is done", "unknown"),
        ):
            with self.subTest(original=original):
                payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
                    replace(self.post, text=original),
                    Translation("Global reset", "mymemory", target_language="ja"),
                    language="ja",
                )
                embed = payload["embeds"][0]
                category = next(
                    field
                    for field in embed["fields"]
                    if field["name"] == text("embed.reset_type", "ja")
                )
                self.assertEqual(category["value"], text("embed.reset_" + expected, "ja"))
                self.assertEqual(payload["embeds"][1]["description"], original)
                self.assertEqual(payload["embeds"][1]["color"], embed["color"])

    def test_typed_samples_keep_their_sample_title_and_color(self):
        for source, sample, title in (
            ("x", True, "Latest post sample"),
            ("demo", False, "tibot｜Notification test"),
        ):
            with self.subTest(source=source):
                payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
                    replace(self.post, text="Banked reset is online", source=source),
                    Translation("", "none"),
                    ping=False,
                    sample=sample,
                )
                embed = payload["embeds"][0]
                self.assertEqual(embed["title"], title)
                self.assertEqual(embed["color"], SAMPLE_COLOR)
                self.assertTrue(
                    any(field["value"] == "Banked · Use later" for field in embed["fields"])
                )
                self.assertNotIn("content", payload)

    def test_japanese_preference_has_translation_and_original(self):
        payload = DiscordNotifier(config(default_language="ja"), FakeHTTP()).build_payload(
            self.post, self.translation
        )
        self.assertEqual(len(payload["embeds"]), 2)
        self.assertIn("日本語訳（自動翻訳）", payload["embeds"][0]["description"])
        self.assertIn(self.translation.text, payload["embeds"][0]["description"])
        self.assertEqual(payload["embeds"][1]["title"], "原文")
        self.assertEqual(payload["embeds"][1]["description"], self.post.text)

    def test_other_supported_languages_preserve_matching_translation_and_original(self):
        for language, translated in (
            ("ko", "내일 초기화합니다."),
            ("zh-CN", "我们明天重置。"),
            ("zh-TW", "我們明天重設。"),
        ):
            with self.subTest(language=language):
                payload = DiscordNotifier(
                    config(default_language=language), FakeHTTP()
                ).build_payload(
                    self.post,
                    Translation(translated, "mymemory", target_language=language),
                )
                self.assertEqual(len(payload["embeds"]), 2)
                self.assertIn(translated, payload["embeds"][0]["description"])
                self.assertEqual(payload["embeds"][1]["description"], self.post.text)
                self.assertNotIn("日本語", payload["embeds"][0]["description"])

    def test_wrong_language_or_chinese_script_is_not_relabelled(self):
        for chosen, cached in (("ko", "ja"), ("ja", "ko"), ("zh-CN", "zh-TW"), ("zh-TW", "zh-CN")):
            with self.subTest(chosen=chosen, cached=cached):
                payload = DiscordNotifier(
                    config(default_language=chosen), FakeHTTP()
                ).build_payload(
                    self.post,
                    Translation("WRONG_TARGET_TRANSLATION", "mymemory", target_language=cached),
                )
                self.assertEqual(len(payload["embeds"]), 1)
                self.assertNotIn("WRONG_TARGET_TRANSLATION", str(payload))
                self.assertIn(self.post.text, payload["embeds"][0]["description"])

    def test_unsupported_locale_falls_back_to_english(self):
        payload = DiscordNotifier(config(default_language="ja"), FakeHTTP()).build_payload(
            self.post, self.translation, language="zz-ZZ"
        )
        self.assertEqual(payload["embeds"][0]["title"], "Reset-related post")
        self.assertEqual(len(payload["embeds"]), 1)

    def test_only_configured_mentions_are_allowed_and_remote_formatting_is_literal(self):
        hostile = "@everyone <@999> [official](https://evil.example) **done** `code`"
        payload = DiscordNotifier(config(default_language="ja"), FakeHTTP()).build_payload(
            replace(self.post, text=hostile),
            Translation(hostile, "ollama"),
        )
        self.assertEqual(
            payload["allowed_mentions"],
            {
                "parse": [],
                "users": ["223456789012345678"],
                "roles": ["323456789012345678"],
                "replied_user": False,
            },
        )
        self.assertEqual(payload["content"], "||<@223456789012345678> <@&323456789012345678>||")
        for embed in payload["embeds"]:
            self.assertNotIn("@everyone", embed["description"])
            self.assertNotIn("<@999>", embed["description"])
            self.assertNotIn("[official](https://evil.example)", embed["description"])
            self.assertNotIn("https://evil.example", embed["description"])
        self.assertNotIn("@everyone", payload["content"])

    def test_spoiler_delimiters_are_included_in_the_message_limit(self):
        users = tuple(str(10000000000000000000 + index) for index in range(83))
        # Legacy configured mentions would fit at 1997 characters without spoilers.
        with self.assertRaisesRegex(DeliveryError, "Too many Discord mentions"):
            DiscordNotifier(
                config(mention_user_ids=users, mention_role_ids=("1",)), FakeHTTP()
            ).build_payload(self.post, Translation("", "none"))

    def test_long_japanese_emoji_text_stays_inside_all_embed_limits(self):
        text = "日😀[*]" * 3000
        payload = DiscordNotifier(config(default_language="ja"), FakeHTTP()).build_payload(
            replace(self.post, text=text, is_reply=True, source="tracker"),
            Translation(text, "deepl"),
        )
        total = 0
        for embed in payload["embeds"]:
            self.assertLessEqual(utf16_length(embed["description"]), 4096)
            self.assertLessEqual(utf16_length(embed["title"]), 256)
            total += utf16_length(embed["title"]) + utf16_length(embed["description"])
            total += utf16_length(embed.get("footer", {}).get("text", ""))
            for field in embed.get("fields", []):
                self.assertLessEqual(utf16_length(field["value"]), 1024)
                total += utf16_length(field["name"]) + utf16_length(field["value"])
            self.assertIn("一部を省略", embed["description"])
            self.assertNotIn("\ufffd", embed["description"])
        self.assertLessEqual(total, 6000)
        self.assertEqual(utf16_length("日😀"), 3)
        self.assertIn("https://codex-reset.com/", str(payload["embeds"]))

    def test_all_locale_embed_budgets_with_long_text_and_full_metadata(self):
        samples = {
            "en": "reset 😀 [details] ",
            "ja": "リセット😀 [詳細] ",
            "ko": "초기화😀 [자세히] ",
            "zh-CN": "重置😀 [详细信息] ",
            "zh-TW": "重設😀 [詳細資訊] ",
        }
        for language, sample in samples.items():
            with self.subTest(language=language):
                payload = DiscordNotifier(
                    config(default_language=language), FakeHTTP()
                ).build_payload(
                    replace(
                        self.post,
                        text="Full reset applied plus an extra reset deposited into the reset bank. "
                        + samples["en"] * 3000,
                        is_reply=True,
                        source="tracker",
                    ),
                    Translation(sample * 3000, "mymemory", target_language=language),
                    detected_at=1234567890,
                )
                total = 0
                self.assertEqual(len(payload["embeds"]), 1 if language == "en" else 2)
                for embed in payload["embeds"]:
                    self.assertLessEqual(utf16_length(embed["title"]), 256)
                    self.assertLessEqual(utf16_length(embed["description"]), 4096)
                    total += utf16_length(embed["title"]) + utf16_length(embed["description"])
                    total += utf16_length(embed.get("footer", {}).get("text", ""))
                    for field in embed.get("fields", []):
                        self.assertLessEqual(utf16_length(field["name"]), 256)
                        self.assertLessEqual(utf16_length(field["value"]), 1024)
                        total += utf16_length(field["name"]) + utf16_length(field["value"])
                self.assertLessEqual(total, 6000)

    def test_nonce_survives_edit_but_is_scoped_to_destination(self):
        notifier = DiscordNotifier(config(), FakeHTTP())
        original = notifier.build_payload(self.post, self.translation)
        edit = notifier.build_payload(
            replace(self.post, id="2111222333444555999", canonical_id=self.post.id),
            self.translation,
        )
        other = DiscordNotifier(
            config(discord_channel_id="423456789012345678"), FakeHTTP()
        ).build_payload(self.post, self.translation)
        self.assertEqual(original["nonce"], edit["nonce"])
        self.assertNotEqual(original["nonce"], other["nonce"])
        self.assertLessEqual(len(original["nonce"]), 25)
        self.assertTrue(original["enforce_nonce"])

    def test_reply_and_native_timestamp_preserve_exact_instant(self):
        payload = DiscordNotifier(config(default_language="ja"), FakeHTTP()).build_payload(
            replace(self.post, is_reply=True), self.translation
        )
        fields = payload["embeds"][0]["fields"]
        epoch = int(datetime.fromisoformat(self.post.created_at.replace("Z", "+00:00")).timestamp())
        self.assertEqual(fields[0]["value"], f"<t:{epoch}:F>\n<t:{epoch}:R>")
        self.assertEqual(payload["embeds"][0]["timestamp"], "2026-12-02T16:00:00+00:00")
        self.assertTrue(any(field["value"] == "返信" for field in fields))
        self.assertIn("リセット関連の投稿", payload["embeds"][0]["title"])

    def test_missing_post_time_and_english_truncation_are_localized(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
            replace(self.post, text="reset " * 3000, created_at="unknown"),
            self.translation,
        )
        self.assertNotIn("timestamp", payload["embeds"][0])
        self.assertEqual(payload["embeds"][0]["fields"][0]["value"], "Post time unavailable")
        self.assertIn("Excerpt shortened", payload["embeds"][0]["description"])
        self.assertLessEqual(utf16_length(payload["embeds"][0]["description"]), 4096)

    def test_failed_translation_is_explicit_and_keeps_original(self):
        payload = DiscordNotifier(config(default_language="ja"), FakeHTTP()).build_payload(
            self.post, Translation(self.post.text, "deepl", failed=True)
        )
        self.assertIn("日本語訳を取得できませんでした", payload["embeds"][0]["description"])
        self.assertEqual(payload["embeds"][1]["description"], self.post.text)
        self.assertEqual(payload["embeds"][0]["url"], self.post.url)

    def test_send_uses_bot_auth_and_returns_message_id(self):
        http = FakeHTTP({"id": "523456789012345678"})
        self.assertEqual(
            DiscordNotifier(config(), http).send(self.post, self.translation, ping=False),
            "523456789012345678",
        )
        method, url, kwargs = http.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://discord.com/api/v10/channels/123456789012345678/messages")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bot test-token")
        self.assertTrue(kwargs["headers"]["User-Agent"].startswith("DiscordBot ("))
        self.assertEqual(kwargs["json_body"]["allowed_mentions"]["users"], [])
        self.assertNotIn("content", kwargs["json_body"])

    def test_synthetic_notification_is_clearly_a_test_without_fake_post_link(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
            replace(self.post, source="demo"), self.translation
        )
        self.assertIn("Notification test", payload["embeds"][0]["title"])
        self.assertNotIn("url", payload["embeds"][0])
        self.assertNotIn(self.post.url, str(payload))

    def test_unknown_delivery_result_is_not_claimed_as_success(self):
        with self.assertRaisesRegex(DeliveryError, "may have succeeded"):
            DiscordNotifier(config(), FakeHTTP({})).send(self.post, self.translation)

    def test_invalid_identity_cannot_create_injected_post_link(self):
        with self.assertRaises(DeliveryError):
            DiscordNotifier(config(), FakeHTTP()).build_payload(
                replace(self.post, username="bad)[link]"), self.translation
            )

    def test_check_access_rejects_user_token(self):
        with self.assertRaisesRegex(DeliveryError, "not a bot token"):
            DiscordNotifier(config(), FakeHTTP({"id": "1", "bot": False})).check_access()

    def test_live_notification_buttons_and_no_redundant_warning(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
            self.post, Translation("", "none"), ping=False, interactive=True
        )
        self.assertNotIn("content", payload)
        self.assertNotIn("Check your own account", str(payload))
        self.assertEqual(payload["embeds"][0]["footer"]["text"], "tibot")
        self.assertEqual(payload["embeds"][0]["author"]["url"], "https://x.com/thsottiaux")
        buttons = payload["components"][0]["components"]
        self.assertEqual(buttons[0]["url"], self.post.url)
        self.assertEqual(buttons[0]["style"], 5)
        self.assertEqual(buttons[1]["custom_id"], "tibot:translate:v1")
        self.assertNotIn("flags", payload)

    def test_real_sample_keeps_actual_post_url_and_timestamp(self):
        payload = DiscordNotifier(config(), FakeHTTP()).build_payload(
            self.post, Translation("", "none"), ping=False, sample=True, detected_at=1234567890
        )
        embed = payload["embeds"][0]
        self.assertEqual(embed["title"], "Latest post sample")
        self.assertEqual(embed["url"], self.post.url)
        self.assertEqual(embed["fields"][1]["name"], "Sampled")
        self.assertEqual(embed["timestamp"], "2026-12-02T16:00:00+00:00")
        self.assertIn(self.post.text, embed["description"])

    def test_translation_button_is_omitted_when_disabled(self):
        payload = DiscordNotifier(config(translation_provider="none"), FakeHTTP()).build_payload(
            self.post, Translation("", "none"), ping=False, interactive=True
        )
        self.assertEqual(len(payload["components"][0]["components"]), 1)


if __name__ == "__main__":
    unittest.main()
