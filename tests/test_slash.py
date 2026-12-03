"""Real command schema and callback checks; Discord requests are never sent."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from tibot.config import Config
from tibot.i18n import DISCORD_LOCALES, LANGUAGE_NAMES, text
from tibot.models import Batch, Post, Translation
from tibot.routes import Routes
from tibot.sources import SourceError

CHANNEL = 123456789012345678
USER = 234567890123456789
GUILD = 345678901234567890
DM = 456789012345678901


@unittest.skipUnless(importlib.util.find_spec("discord"), "discord.py is not installed")
class SlashTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import discord

        from tibot.bot import TrackerClient

        self.discord = discord
        self.directory = tempfile.TemporaryDirectory()
        self.state = Routes(Path(self.directory.name))
        self.latest_post = Post(
            "2111222333444555666",
            "A real latest reset post.",
            "2026-12-02T16:00:00Z",
            source="tracker",
        )
        self.older_post = Post(
            "2111222333444555665", "An older reset post.", "2026-12-01T16:00:00Z", source="tracker"
        )
        self.source = Mock()
        self.source.fetch.return_value = Batch(
            [self.latest_post, self.older_post], self.latest_post.id
        )
        self.translator = Mock()
        self.translator.translate.side_effect = lambda post, target_language: Translation(
            f"Translated {post.id}", "mymemory", target_language=target_language
        )
        self.client = TrackerClient(Config(), self.state, self.source, self.translator, None)
        self.group = self.client.tree.get_command("tibot")

    async def asyncTearDown(self):
        await self.client.close()
        self.state.close()
        self.directory.cleanup()

    def interaction(self, *, manager=False):
        response = SimpleNamespace(
            is_done=Mock(return_value=False),
            send_message=AsyncMock(),
            defer=AsyncMock(),
        )
        response.defer.side_effect = lambda **kwargs: response.is_done.configure_mock(
            return_value=True
        )
        return SimpleNamespace(
            user=SimpleNamespace(id=USER, create_dm=AsyncMock()),
            guild_id=GUILD,
            channel_id=CHANNEL,
            channel=Mock(spec=self.discord.TextChannel),
            locale=self.discord.Locale.japanese,
            response=response,
            followup=SimpleNamespace(send=AsyncMock()),
            permissions=self.discord.Permissions(manage_channels=manager),
            app_permissions=self.discord.Permissions(
                view_channel=True, send_messages=True, embed_links=True
            ),
        )

    def test_command_tree_and_stable_option_values(self):
        self.assertEqual(self.group.name, "tibot")
        self.assertIsNone(self.client.tree.get_command("reset"))
        self.assertEqual(
            {cmd.name for cmd in self.group.commands},
            {"channel", "mention", "dm", "language", "status", "test", "help"},
        )
        self.assertEqual(
            {cmd.name for cmd in self.group.get_command("channel").commands}, {"on", "off"}
        )
        self.assertEqual(
            {cmd.name for cmd in self.group.get_command("mention").commands},
            {"add", "remove", "list"},
        )
        self.assertEqual({cmd.name for cmd in self.group.get_command("dm").commands}, {"on", "off"})
        options = {p.name: p for p in self.group.get_command("language").parameters}
        self.assertEqual(
            {c.value for c in options["value"].choices}, {"en", "ja", "ko", "zh-CN", "zh-TW"}
        )
        self.assertEqual({c.value for c in options["scope"].choices}, {"me", "channel"})
        self.assertEqual(options["scope"].default, "me")
        self.assertFalse(self.client.intents.message_content)
        self.assertFalse(self.client.intents.members)

    async def test_discord_payload_has_english_defaults_and_all_supported_localizations(self):
        from tibot.bot import CommandTranslator

        translator = CommandTranslator()
        await self.client.tree.set_translator(translator)
        payload = await self.group.get_translated_payload(self.client.tree, translator)
        self.assertEqual(payload["description"], text("command.group.reset", "en"))
        for language in DISCORD_LOCALES:
            self.assertEqual(
                payload["description_localizations"][language],
                text("command.group.reset", language),
            )

        def check(node):
            if "description" in node:
                self.assertTrue(1 <= len(node["description"]) <= 100)
                self.assertEqual(set(node["description_localizations"]), set(DISCORD_LOCALES))
                for description in node["description_localizations"].values():
                    self.assertTrue(1 <= len(description) <= 100)
                self.assertFalse(node.get("name_localizations"))
            for child in node.get("options", []):
                check(child)

        check(payload)
        language = next(c for c in payload["options"] if c["name"] == "language")
        scope = next(p for p in language["options"] if p["name"] == "scope")
        for language in DISCORD_LOCALES:
            self.assertEqual(
                scope["choices"][0]["name_localizations"][language],
                text("command.scope.me", language),
            )

    async def test_unsupported_client_locale_keeps_english_command_default(self):
        from tibot.bot import CommandTranslator, command_text

        translator = CommandTranslator()
        self.assertIsNone(
            await translator.translate(
                command_text("command.status"), self.discord.Locale.french, None
            )
        )
        from discord import app_commands

        self.assertIsNone(
            await translator.translate(
                app_commands.locale_str("tibot"), self.discord.Locale.japanese, None
            )
        )

    async def test_private_replies_default_to_english_even_with_japanese_client(self):
        interaction = self.interaction()
        await self.group.get_command("status").callback(interaction)
        sent = interaction.response.send_message.call_args
        self.assertEqual(sent.kwargs["embed"].title, "tibot | Status")
        self.assertIn("@thsottiaux", sent.kwargs["embed"].fields[0].value)
        self.assertTrue(sent.kwargs["ephemeral"])
        self.assertEqual(sent.kwargs["allowed_mentions"].to_dict(), {"parse": []})

    async def test_personal_language_changes_only_caller_and_confirms_in_new_language(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(DM, "dm", USER)
        interaction = self.interaction()
        await self.group.get_command("language").callback(interaction, "ja")
        self.assertEqual(self.state.user_language(USER), "ja")
        self.assertEqual(self.state.language_for(DM), "ja")
        self.assertEqual(self.state.language_for(CHANNEL), "en")
        self.assertEqual(self.state.user_language(USER + 1), "en")
        self.assertIn(
            "変更しました", interaction.response.send_message.call_args.kwargs["embed"].description
        )

    async def test_channel_language_requires_management_permission(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        interaction = self.interaction()
        await self.group.get_command("language").callback(interaction, "ja", "channel")
        self.assertEqual(self.state.language_for(CHANNEL), "en")
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("reply.guild_manager"),
        )

    async def test_new_personal_languages_are_selectable_and_confirm_in_the_selected_language(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(DM, "dm", USER)
        for language in ("ko", "zh-CN", "zh-TW"):
            with self.subTest(language=language):
                interaction = self.interaction()
                await self.group.get_command("language").callback(interaction, language)
                self.assertEqual(self.state.language_for(DM), language)
                self.assertEqual(self.state.language_for(CHANNEL), "en")
                self.assertEqual(
                    interaction.response.send_message.call_args.kwargs["embed"].description,
                    text("reply.language_me", language, language=LANGUAGE_NAMES[language]),
                )

    async def test_manager_can_change_only_current_channel_language(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.enable(CHANNEL + 1, "guild", GUILD)
        interaction = self.interaction(manager=True)
        await self.group.get_command("language").callback(interaction, "ja", "channel")
        self.assertEqual(self.state.language_for(CHANNEL), "ja")
        self.assertEqual(self.state.language_for(CHANNEL + 1), "en")
        self.assertEqual(self.state.user_language(USER), "en")

    async def test_invalid_scope_cannot_change_personal_preference(self):
        interaction = self.interaction(manager=True)
        await self.group.get_command("language").callback(interaction, "ja", "someone_else")
        self.assertEqual(self.state.user_language(USER), "en")
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("reply.scope_invalid"),
        )

    async def test_dm_confirmation_uses_saved_personal_language(self):
        self.state.set_user_language(USER, "ja")
        interaction = self.interaction()
        channel = SimpleNamespace(id=DM, send=AsyncMock())
        interaction.user.create_dm.return_value = channel
        await self.group.get_command("dm").get_command("on").callback(interaction)
        self.assertEqual(
            channel.send.call_args.kwargs["embed"].description, text("reply.dm_confirmation", "ja")
        )
        self.assertEqual(
            interaction.followup.send.call_args.kwargs["embed"].description,
            text("reply.dm_enabled", "ja"),
        )
        self.assertEqual(self.state.language_for(DM), "ja")

    async def test_channel_subscription_requires_manager_and_bot_permissions(self):
        command = self.group.get_command("channel").get_command("on")
        interaction = self.interaction()
        await command.callback(interaction)
        self.assertIsNone(self.state.get_route(CHANNEL))
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("reply.guild_manager"),
        )

        interaction = self.interaction(manager=True)
        interaction.app_permissions.embed_links = False
        await command.callback(interaction)
        self.assertIsNone(self.state.get_route(CHANNEL))
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("reply.bot_permissions"),
        )

        interaction = self.interaction(manager=True)
        await command.callback(interaction)
        self.assertEqual(self.state.get_route(CHANNEL)["owner_id"], str(GUILD))

    async def test_members_cannot_change_other_members_mention_settings(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        other = Mock(spec=self.discord.Member, id=USER + 1, bot=False)
        interaction = self.interaction()
        commands = self.group.get_command("mention")
        await commands.get_command("add").callback(interaction, other)
        self.assertEqual(self.state.mention_ids(CHANNEL), [])
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("reply.manage_other_users"),
        )

        self.state.add_mention(CHANNEL, other.id)
        interaction = self.interaction()
        await commands.get_command("remove").callback(interaction, other)
        self.assertEqual(self.state.mention_ids(CHANNEL), [str(other.id)])

    async def test_member_can_subscribe_and_unsubscribe_themselves(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        interaction = self.interaction()
        interaction.user = Mock(spec=self.discord.Member, id=USER, bot=False)
        interaction.channel.permissions_for.return_value = self.discord.Permissions(
            view_channel=True
        )
        commands = self.group.get_command("mention")
        await commands.get_command("add").callback(interaction)
        self.assertEqual(self.state.mention_ids(CHANNEL), [str(USER)])
        await commands.get_command("remove").callback(interaction)
        self.assertEqual(self.state.mention_ids(CHANNEL), [])

    async def test_refused_confirmation_dm_does_not_create_a_subscription(self):
        interaction = self.interaction()
        channel = SimpleNamespace(id=DM, send=AsyncMock())
        channel.send.side_effect = self.discord.Forbidden(
            SimpleNamespace(status=403, reason="Forbidden"), "Cannot send messages"
        )
        interaction.user.create_dm.return_value = channel
        await self.group.get_command("dm").get_command("on").callback(interaction)
        self.assertIsNone(self.state.dm_route(USER))
        self.assertEqual(
            interaction.followup.send.call_args.kwargs["embed"].description,
            text("reply.dm_unavailable"),
        )

    async def test_channel_test_uses_channel_language_and_pings_only_the_invoker(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.set_channel_language(CHANNEL, "zh-TW")
        self.state.set_user_language(USER, "ko")
        self.state.add_mention(CHANNEL, USER)
        self.state.add_mention(CHANNEL, USER + 1)
        self.client.runner.send_embed = AsyncMock(return_value="567890123456789012")
        interaction = self.interaction(manager=True)
        await self.group.get_command("test").callback(interaction, ping_me=True)

        sent = self.client.runner.send_embed.call_args
        self.assertEqual(sent.args[0], CHANNEL)
        self.assertEqual(sent.args[1], self.latest_post)
        self.assertTrue(sent.kwargs["sample"])
        self.assertFalse(self.state.source(self.client.runner.key)["initialized"])
        self.assertEqual(sent.args[2].target_language, "zh-TW")
        self.assertEqual(sent.args[2].text, f"Translated {self.latest_post.id}")
        interaction.user.create_dm.assert_not_awaited()
        self.assertEqual(sent.kwargs["mention_user_ids"], (str(USER),))

    async def test_default_channel_sample_does_not_ping_registered_members(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.add_mention(CHANNEL, USER)
        self.state.add_mention(CHANNEL, USER + 1)
        self.client.runner.send_embed = AsyncMock(return_value="567890123456789012")
        interaction = self.interaction(manager=True)
        await self.group.get_command("test").callback(interaction)
        sent = self.client.runner.send_embed.call_args
        self.assertTrue(sent.kwargs["sample"])
        self.assertEqual(sent.kwargs.get("mention_user_ids", ()), ())
        self.assertEqual(sent.args[1], self.latest_post)

    async def test_channel_sample_with_ping_requires_registered_invoker(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.add_mention(CHANNEL, USER + 1)
        self.client.runner.send_embed = AsyncMock()
        interaction = self.interaction(manager=True)
        await self.group.get_command("test").callback(interaction, ping_me=True)
        self.client.runner.send_embed.assert_not_awaited()
        self.source.fetch.assert_not_called()
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("reply.mention_register_first"),
        )

    async def test_channel_sample_rechecks_mentions_after_fetching_the_post(self):
        for change in ("unsubscribe", "disable_channel"):
            with self.subTest(change=change):
                self.state.enable(CHANNEL, "guild", GUILD)
                self.state.add_mention(CHANNEL, USER)

                async def latest_sample(language):
                    if change == "unsubscribe":
                        self.state.remove_mention(CHANNEL, USER)
                    else:
                        self.state.disable(CHANNEL)
                    return self.latest_post, Translation("", "none", target_language=language)

                self.client.runner.latest_sample = AsyncMock(side_effect=latest_sample)
                self.client.runner.send_embed = AsyncMock()
                interaction = self.interaction(manager=True)
                await self.group.get_command("test").callback(interaction, ping_me=True)
                self.client.runner.latest_sample.assert_awaited_once_with("en")
                self.client.runner.send_embed.assert_not_awaited()
                sent = interaction.followup.send.call_args.kwargs
                self.assertEqual(sent["embed"].description, text("reply.mention_register_first"))
                self.assertEqual(sent["embed"].color.value, 0xED4245)
                self.assertTrue(sent["ephemeral"])

    async def test_dm_sample_targets_only_the_invoker_without_mentions(self):
        self.state.set_user_language(USER, "ko")
        self.client.runner.send_embed = AsyncMock(return_value="567890123456789012")
        command = self.group.get_command("test")
        interaction = self.interaction()
        await command.callback(interaction, dm=True, ping_me=True)
        interaction.user.create_dm.assert_not_awaited()
        self.client.runner.send_embed.assert_not_awaited()

        interaction = self.interaction()
        interaction.user.create_dm.return_value = SimpleNamespace(id=DM)
        await command.callback(interaction, dm=True)
        sent = self.client.runner.send_embed.call_args
        self.assertEqual(sent.args[0], DM)
        self.assertEqual(sent.args[2].target_language, "ko")
        self.assertEqual(sent.kwargs["language"], "ko")
        self.assertEqual(sent.kwargs.get("mention_user_ids", ()), ())
        self.assertIsNone(self.state.dm_route(USER))

    async def test_help_is_localized_embed(self):
        self.state.set_user_language(USER, "ja")
        interaction = self.interaction()
        await self.group.get_command("help").callback(interaction)
        sent = interaction.response.send_message.call_args
        self.assertEqual(sent.kwargs["embed"].title, text("help.title", "ja"))
        self.assertTrue(sent.kwargs["ephemeral"])
        self.assertFalse(sent.args)
        fields = sent.kwargs["embed"].fields
        self.assertEqual(len(fields), 4)
        self.assertIn("/tibot channel on", fields[0].value)
        self.assertIn("/tibot help", fields[3].value)

    async def test_sample_fetch_failure_sends_no_notification_or_ping(self):
        self.state.enable(CHANNEL, "guild", GUILD)
        self.state.add_mention(CHANNEL, USER)
        self.source.fetch.side_effect = SourceError("offline")
        self.client.runner.send_embed = AsyncMock()
        interaction = self.interaction(manager=True)
        await self.group.get_command("test").callback(interaction, ping_me=True)
        self.client.runner.send_embed.assert_not_awaited()
        self.assertEqual(
            interaction.followup.send.call_args.kwargs["embed"].description,
            text("reply.sample_unavailable"),
        )

    async def test_persistent_translation_button_opens_private_language_picker(self):
        from tibot.ui import TranslationView

        self.state.remember_notification(CHANNEL, "567890123456789012", self.latest_post)
        view = TranslationView(self.client.runner)
        self.assertTrue(view.is_persistent())
        interaction = self.interaction()
        interaction.message = SimpleNamespace(id=567890123456789012)
        await view.children[0].callback(interaction)
        sent = interaction.response.send_message.call_args.kwargs
        self.assertTrue(sent["ephemeral"])
        select = sent["view"].children[0]
        self.assertEqual(
            {option.value for option in select.options}, {"en", "ja", "ko", "zh-CN", "zh-TW"}
        )
        select._values = ["ja"]
        interaction = self.interaction()
        await select.callback(interaction)
        translated = interaction.followup.send.call_args.kwargs
        self.assertTrue(translated["ephemeral"])
        self.assertIn(self.latest_post.id, translated["embed"].description)
        self.translator.translate.assert_called_once_with(self.latest_post, target_language="ja")
        await self.client.runner.translate_post(self.latest_post, "ja")
        self.assertEqual(self.translator.translate.call_count, 1)

    async def test_translation_button_does_not_fetch_unregistered_post(self):
        from tibot.ui import TranslationView

        view = TranslationView(self.client.runner)
        interaction = self.interaction()
        interaction.message = SimpleNamespace(id=567890123456789012)
        await view.children[0].callback(interaction)
        self.assertEqual(
            interaction.response.send_message.call_args.kwargs["embed"].description,
            text("translate.unavailable"),
        )
        self.translator.translate.assert_not_called()
