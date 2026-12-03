"""Catalog validation and durable language preferences, without network access."""

import tempfile
import unittest
from enum import Enum
from pathlib import Path
from string import Formatter
from unittest.mock import patch

from tibot.i18n import SUPPORTED_LANGUAGES, catalog, normalize_locale, resolve_locale, text
from tibot.models import Translation
from tibot.routes import RouteError, Routes

CHANNEL = "123456789012345678"
DM = "234567890123456789"
USER = "345678901234567890"
GUILD = "456789012345678901"


class CatalogTests(unittest.TestCase):
    def test_language_tags_and_unsupported_fallback(self):
        class Locale(Enum):
            japanese = "ja"

        self.assertEqual(normalize_locale(Locale.japanese), "ja")
        self.assertEqual(normalize_locale("ja-JP"), "ja")
        self.assertEqual(normalize_locale("en_US"), "en")
        self.assertEqual(normalize_locale("fr"), "en")
        self.assertEqual(normalize_locale("../../ja"), "en")
        self.assertEqual(normalize_locale(None), "en")

    def test_korean_and_chinese_script_resolution(self):
        for value, expected in (
            ("ko-KR", "ko"),
            ("KO", "ko"),
            ("zh", "zh-CN"),
            ("zh_cn", "zh-CN"),
            ("ZH-TW", "zh-TW"),
            ("zh-Hans", "zh-CN"),
            ("zh-Hant", "zh-TW"),
            ("zh-Hans-TW", "zh-CN"),
            ("zh-Hant-CN", "zh-TW"),
            ("zh-SG", "zh-CN"),
            ("zh-HK", "zh-TW"),
            ("zh-MO", "zh-TW"),
        ):
            with self.subTest(value=value):
                self.assertEqual(resolve_locale(value), expected)
                self.assertEqual(normalize_locale(value), expected)
        self.assertIsNone(resolve_locale("fr"))
        self.assertIsNone(resolve_locale("zh/../../ja"))
        self.assertEqual(normalize_locale("unsupported", "zh-TW"), "zh-TW")

    def test_catalogs_have_matching_keys_and_format_fields(self):
        english = catalog("en")
        self.assertTrue(english)
        formatter = Formatter()
        for language in SUPPORTED_LANGUAGES:
            localized = catalog(language)
            self.assertEqual(set(localized), set(english), language)
            for key, template in english.items():
                expected = {name for _, name, _, _ in formatter.parse(template) if name is not None}
                actual = {
                    name for _, name, _, _ in formatter.parse(localized[key]) if name is not None
                }
                self.assertEqual(actual, expected, f"{language}:{key}")
                self.assertTrue(localized[key].strip(), f"{language}:{key}")

    def test_partial_catalog_falls_back_per_key(self):
        with patch(
            "tibot.i18n.catalog",
            side_effect=lambda lang: {"hello": "Hello {name}"} if lang == "en" else {},
        ):
            self.assertEqual(text("hello", "ja", name="Tibo"), "Hello Tibo")

    def test_english_is_default_and_unknown_key_fails(self):
        self.assertEqual(text("reply.test_sent"), "Test embed sent.")
        self.assertEqual(text("reply.test_sent", "fr"), "Test embed sent.")
        self.assertIn("送信", text("reply.test_sent", "ja"))
        with self.assertRaises(KeyError):
            text("not.a.real.message")


class LanguagePreferenceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.state = Routes(Path(self.directory.name))

    def tearDown(self):
        self.state.close()
        self.directory.cleanup()

    def test_unset_languages_default_to_english_or_operator_default(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(DM, "dm", USER)
        self.assertEqual(self.state.language_for(CHANNEL), "en")
        self.assertEqual(self.state.language_for(DM), "en")
        self.assertEqual(self.state.user_language(USER), "en")
        self.assertEqual(self.state.language_for(CHANNEL, "ja"), "ja")
        self.assertEqual(self.state.language_for(DM, "ja"), "ja")

    def test_channel_and_personal_languages_are_independent_and_persistent(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.set_channel_language(CHANNEL, "en")
        self.state.set_user_language(USER, "ja")
        self.state.enable(DM, "dm", USER)
        self.state.close()
        self.state = Routes(Path(self.directory.name))
        self.assertEqual(self.state.language_for(CHANNEL), "en")
        self.assertEqual(self.state.language_for(DM), "ja")
        self.assertEqual(self.state.user_language(USER), "ja")
        self.assertEqual(self.state.user_language(GUILD), "en")
        self.state.set_channel_language(CHANNEL, "ja")
        self.state.set_user_language(USER, "en")
        self.assertEqual(self.state.language_for(CHANNEL), "ja")
        self.assertEqual(self.state.language_for(DM), "en")

    def test_language_choice_survives_subscriptions_being_disabled(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(DM, "dm", USER)
        self.state.set_channel_language(CHANNEL, "ja")
        self.state.set_user_language(USER, "ja")
        self.state.disable(CHANNEL)
        self.state.disable(DM)
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(DM, "dm", USER)
        self.assertEqual(self.state.language_for(CHANNEL), "ja")
        self.assertEqual(self.state.language_for(DM), "ja")

    def test_invalid_settings_do_not_change_existing_preferences(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.set_user_language(USER, "ja")
        with self.assertRaises(RouteError):
            self.state.set_user_language(USER, "unsupported")
        with self.assertRaises(RouteError):
            self.state.set_channel_language(CHANNEL, "unsupported")
        with self.assertRaises(RouteError):
            self.state.set_channel_language(DM, "ja")
        self.assertEqual(self.state.user_language(USER), "ja")
        self.assertEqual(self.state.language_for(CHANNEL), "en")

    def test_korean_and_chinese_preferences_survive_restart_without_collapsing_scripts(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(DM, "dm", USER)
        self.state.set_channel_language(CHANNEL, "zh-CN")
        self.state.set_user_language(USER, "zh-TW")
        self.state.set_user_language(GUILD, "ko")
        self.state.close()
        self.state = Routes(Path(self.directory.name))
        self.assertEqual(self.state.language_for(CHANNEL), "zh-CN")
        self.assertEqual(self.state.language_for(DM), "zh-TW")
        self.assertEqual(self.state.user_language(GUILD), "ko")

    def test_old_database_gains_preferences_without_losing_subscriptions(self):
        self.state.enable(CHANNEL, "guild", GUILD, now=100)
        self.state.add_mention(CHANNEL, USER)
        # Model an earlier v1 database, which had no preferences table.
        with self.state.db:
            self.state.db.execute("DROP TABLE language_preferences")
        self.state.close()
        self.state = Routes(Path(self.directory.name))
        self.assertEqual(self.state.get_route(CHANNEL)["subscribed_at"], 100)
        self.assertEqual(self.state.mention_ids(CHANNEL), [USER])
        self.assertEqual(self.state.language_for(CHANNEL), "en")
        self.state.set_channel_language(CHANNEL, "ja")
        self.assertEqual(self.state.language_for(CHANNEL), "ja")


class TranslationCacheTests(unittest.TestCase):
    def test_cached_translation_matches_provider_and_resolved_language(self):
        translation = Translation("翻譯", "mymemory", target_language="zh-Hant")
        self.assertTrue(translation.matches("mymemory", "zh-TW"))
        self.assertFalse(translation.matches("deepl", "zh-TW"))
        self.assertFalse(translation.matches("mymemory", "zh-CN"))
        self.assertFalse(translation.matches("mymemory", "unsupported"))

    def test_unknown_cached_language_is_not_an_english_translation(self):
        translation = Translation("text", "mymemory", target_language="unknown")
        self.assertFalse(translation.matches("mymemory", "en"))
        self.assertFalse(translation.matches("mymemory", "unknown"))

    def test_legacy_cache_without_language_remains_japanese(self):
        translation = Translation(**{"text": "翻訳", "provider": "mymemory"})
        self.assertTrue(translation.matches("mymemory", "ja-JP"))
        self.assertFalse(translation.matches("mymemory", "ko"))
