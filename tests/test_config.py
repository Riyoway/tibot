"""Configuration boundary tests without real credentials or environment state."""

import os
import traceback
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tibot.config import Config, ConfigError, load_env

SECRET = "fictional-credential-do-not-include-in-errors"
CHANNEL = "123456789012345678"
USER = "234567890123456789"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / ".env"
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def write(self, text):
        self.path.write_text(text, encoding="utf-8")

    def assert_redacted(self, exc):
        self.assertNotIn(SECRET, str(exc))
        self.assertNotIn(SECRET, repr(exc))
        rendered = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.assertNotIn(SECRET, rendered)

    def test_env_values_are_literal_and_never_evaluated_or_expanded(self):
        marker = Path(self.directory.name) / "not-created"
        literal = f"$(touch {marker}) `touch {marker}` $SENSITIVE ${{SENSITIVE}} \\n"
        self.write(f"\ufeff# comment\nPAYLOAD=\"{literal}\"\nSINGLE='${{SENSITIVE}}'\n")
        os.environ["SENSITIVE"] = SECRET
        values = load_env(self.path)
        self.assertEqual(values["PAYLOAD"], literal)
        self.assertEqual(values["SINGLE"], "${SENSITIVE}")
        self.assertFalse(marker.exists())

    def test_process_environment_overrides_env_file(self):
        self.write("X_USERNAME=fromfile\nX_BEARER_TOKEN=file-token\n")
        os.environ.update(X_USERNAME="@override", X_BEARER_TOKEN=SECRET)
        config = Config.from_env(self.path)
        self.assertEqual(config.username, "override")
        self.assertEqual(config.x_bearer_token, SECRET)
        self.assertNotIn(SECRET, repr(config))

    def test_dotenv_parse_failures_do_not_echo_values(self):
        for content in (f"{SECRET}\n", f"bad key={SECRET}\n", f'X_BEARER_TOKEN="{SECRET}\n'):
            with self.subTest(kind=content.split("=", 1)[0]):
                self.write(content)
                with self.assertRaises(ConfigError) as caught:
                    load_env(self.path)
                self.assert_redacted(caught.exception)

    def test_free_translation_defaults_and_original_only_need_no_credentials(self):
        config = Config.from_env(self.path)
        self.assertEqual(config.default_language, "en")
        self.assertEqual(config.translation_provider, "mymemory")
        config.validate(translation=True)
        with patch.dict(os.environ, {"TRANSLATION_PROVIDER": "none"}, clear=True):
            Config.from_env(self.path).validate(translation=True)

    def test_minimal_env_is_sufficient_for_default_gateway(self):
        template = Path(__file__).resolve().parents[1] / ".env.example"
        self.assertEqual(template.read_text(encoding="utf-8").strip(), "DISCORD_BOT_TOKEN=")
        self.write(f"DISCORD_BOT_TOKEN={SECRET}\n")
        config = Config.from_env(self.path)
        config.validate(source=True, translation=True, gateway=True)
        self.assertEqual(config, Config(discord_bot_token=SECRET))

    def test_default_language_is_explicit_and_validated(self):
        self.write("DEFAULT_LANGUAGE=ja\n")
        self.assertEqual(Config.from_env(self.path).default_language, "ja")
        with patch.dict(os.environ, {"DEFAULT_LANGUAGE": "en"}):
            self.assertEqual(Config.from_env(self.path).default_language, "en")
        with patch.dict(os.environ, {"DEFAULT_LANGUAGE": SECRET}):
            with self.assertRaises(ConfigError) as caught:
                Config.from_env(self.path)
            self.assertIn("DEFAULT_LANGUAGE", str(caught.exception))
            self.assert_redacted(caught.exception)

    def test_new_default_languages_and_chinese_aliases_are_canonicalized(self):
        for value, expected in (
            ("ko", "ko"),
            ("zh-CN", "zh-CN"),
            ("zh-TW", "zh-TW"),
            ("zh-hant", "zh-TW"),
            ("zh-hans", "zh-CN"),
        ):
            with (
                self.subTest(value=value),
                patch.dict(os.environ, {"DEFAULT_LANGUAGE": value}, clear=True),
            ):
                self.assertEqual(Config.from_env(self.path).default_language, expected)

    def test_missing_credentials_report_only_the_setting_name(self):
        os.environ.update(SOURCE="x", TRANSLATION_PROVIDER="deepl")
        config = Config.from_env(self.path)
        for options, setting in [
            ({"source": True}, "X_BEARER_TOKEN"),
            ({"discord": True}, "DISCORD_BOT_TOKEN"),
            ({"translation": True}, "DEEPL_API_KEY"),
        ]:
            with self.subTest(setting=setting), self.assertRaises(ConfigError) as caught:
                config.validate(**options)
            self.assertIn(setting, str(caught.exception))
            self.assert_redacted(caught.exception)

    def test_blank_or_control_character_credentials_are_rejected_without_echo(self):
        cases = [
            ("X_BEARER_TOKEN", {"source": True}),
            ("DISCORD_BOT_TOKEN", {"discord": True}),
            ("DEEPL_API_KEY", {"translation": True}),
        ]
        for setting, options in cases:
            for value in (" \t ", SECRET + "\r\n", SECRET + "\x00"):
                with self.subTest(
                    setting=setting, kind="blank" if not value.strip() else "control"
                ):
                    # The OS rejects NUL in environment values, but .env files
                    # can contain it. Exercise the actual reachable boundary.
                    self.write(f'{setting}="{value}"\n' if "\x00" in value else "")
                    process_values = {"SOURCE": "x", "TRANSLATION_PROVIDER": "deepl"}
                    if "\x00" not in value:
                        process_values[setting] = value
                    with patch.dict(os.environ, process_values, clear=True):
                        config = Config.from_env(self.path)
                        with self.assertRaises(ConfigError) as caught:
                            config.validate(**options)
                    self.assertIn(setting, str(caught.exception))
                    self.assert_redacted(caught.exception)

    def test_invalid_discord_ids_are_redacted(self):
        for setting in ("MENTION_USER_IDS", "MENTION_ROLE_IDS"):
            with self.subTest(setting=setting), patch.dict(os.environ, {setting: SECRET}):
                with self.assertRaises(ConfigError) as caught:
                    Config.from_env(self.path)
                self.assertIn(setting, str(caught.exception))
                self.assert_redacted(caught.exception)
        config = Config(
            discord_bot_token=SECRET, discord_channel_id=SECRET, mention_user_ids=(USER,)
        )
        with self.assertRaises(ConfigError) as caught:
            config.validate(discord=True)
        self.assertIn("DISCORD_CHANNEL_ID", str(caught.exception))
        self.assert_redacted(caught.exception)

    def test_duplicate_mentions_are_removed_and_input_order_preserved(self):
        os.environ["MENTION_USER_IDS"] = f" {USER}, {CHANNEL},{USER}, "
        self.assertEqual(Config.from_env(self.path).mention_user_ids, (USER, CHANNEL))

    def test_mentions_are_required_for_live_discord_validation(self):
        config = Config(discord_bot_token=SECRET, discord_channel_id=CHANNEL)
        with self.assertRaises(ConfigError) as caught:
            config.validate(discord=True)
        self.assertIn("MENTION_USER_IDS", str(caught.exception))
        self.assert_redacted(caught.exception)

    def test_deepl_free_pro_and_explicit_endpoint_selection(self):
        cases = [
            ({}, "https://api-free.deepl.com"),
            ({"DEEPL_API_KEY": SECRET + ":fx"}, "https://api-free.deepl.com"),
            ({"DEEPL_API_KEY": SECRET}, "https://api.deepl.com"),
            (
                {"DEEPL_API_KEY": SECRET, "DEEPL_API_URL": "https://api-free.deepl.com/"},
                "https://api-free.deepl.com",
            ),
        ]
        for values, expected in cases:
            with self.subTest(expected=expected), patch.dict(os.environ, values, clear=True):
                self.assertEqual(Config.from_env(self.path).deepl_api_url, expected)

    def test_api_key_cannot_be_redirected_to_an_arbitrary_deepl_host(self):
        os.environ["DEEPL_API_URL"] = f"https://evil.example/{SECRET}"
        with self.assertRaises(ConfigError) as caught:
            Config.from_env(self.path)
        self.assert_redacted(caught.exception)

    def test_ollama_allows_local_http_but_rejects_remote_http_and_url_credentials(self):
        for url in (
            "http://localhost:11434",
            "http://127.0.0.1:11434",
            "http://[::1]:11434",
            "http://host.docker.internal:11434",
            "https://model.example.test",
        ):
            with self.subTest(url=url), patch.dict(os.environ, {"OLLAMA_URL": url}, clear=True):
                self.assertEqual(Config.from_env(self.path).ollama_url, url)
        for url in (
            f"http://remote.example.test/{SECRET}",
            f"https://{SECRET}@model.example.test",
            f"https://model.example.test/?token={SECRET}",
        ):
            with (
                self.subTest(kind=url.split(":", 1)[0]),
                patch.dict(os.environ, {"OLLAMA_URL": url}, clear=True),
            ):
                with self.assertRaises(ConfigError) as caught:
                    Config.from_env(self.path)
                self.assert_redacted(caught.exception)

    def test_invalid_polling_interval_is_redacted(self):
        for value in (SECRET, "0", "59", "86401"):
            with (
                self.subTest(value="invalid"),
                patch.dict(os.environ, {"POLL_SECONDS": value}, clear=True),
            ):
                with self.assertRaises(ConfigError) as caught:
                    Config.from_env(self.path)
                self.assertIn("POLL_SECONDS", str(caught.exception))
                self.assert_redacted(caught.exception)

    def test_tracker_cannot_silently_track_another_account(self):
        config = Config(source="tracker", username="another")
        with self.assertRaises(ConfigError) as caught:
            config.validate(source=True)
        self.assertIn("@thsottiaux", str(caught.exception))

    def test_key_and_identifier_errors_do_not_include_secret_values(self):
        for setting in (
            "X_USERNAME",
            "X_USER_ID",
            "SOURCE",
            "X_FIELD_STYLE",
            "TRANSLATION_PROVIDER",
        ):
            with (
                self.subTest(setting=setting),
                patch.dict(os.environ, {setting: SECRET}, clear=True),
            ):
                with self.assertRaises(ConfigError) as caught:
                    Config.from_env(self.path)
                self.assert_redacted(caught.exception)


if __name__ == "__main__":
    unittest.main()
