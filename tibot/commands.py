"""Localized slash commands and settings, separate from the Gateway lifecycle."""

from __future__ import annotations

import logging
import time
from contextlib import suppress

import discord
from discord import app_commands

from .config import Config
from .delivery import DeliveryError
from .http import HttpError
from .i18n import DISCORD_LOCALES, LANGUAGE_NAMES, SUPPORTED_LANGUAGES, text
from .multidelivery import MultiRunner
from .routes import RouteError, Routes
from .samples import sample_notification

LOG = logging.getLogger("tibot")
NO_MENTIONS = discord.AllowedMentions.none()


def command_text(key: str) -> app_commands.locale_str:
    return app_commands.locale_str(text(key, "en"), key=key)


class CommandTranslator(app_commands.Translator):
    async def translate(
        self,
        string: app_commands.locale_str,
        locale: discord.Locale,
        context: app_commands.TranslationContext,
    ) -> str | None:
        key = string.extras.get("key")
        language = DISCORD_LOCALES.get(locale.value)
        if language is not None and key:
            return text(key, language)
        # Preserve English defaults and all canonical command/parameter names.
        return None


async def reply(interaction: discord.Interaction, message: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=True, allowed_mentions=NO_MENTIONS)
    else:
        await interaction.response.send_message(
            message, ephemeral=True, allowed_mentions=NO_MENTIONS
        )


def guild_channel(interaction: discord.Interaction) -> bool:
    return interaction.guild_id is not None and isinstance(interaction.channel, discord.TextChannel)


def can_manage(interaction: discord.Interaction) -> bool:
    return (
        interaction.permissions.manage_channels
        or interaction.permissions.manage_guild
        or interaction.permissions.administrator
    )


class ResetCommands:
    """Register the existing command tree against explicit settings and delivery services."""

    def __init__(self, config: Config, state: Routes, runner: MultiRunner) -> None:
        self.config = config
        self.state = state
        self.runner = runner

    def user_language(self, interaction: discord.Interaction) -> str:
        return self.state.user_language(interaction.user.id, self.config.default_language)

    def message(self, interaction: discord.Interaction, key: str, **values: object) -> str:
        return text(key, self.user_language(interaction), **values)

    async def respond(self, interaction: discord.Interaction, key: str, **values: object) -> None:
        await reply(interaction, self.message(interaction, key, **values))

    def register(self, tree: app_commands.CommandTree) -> None:
        root = app_commands.Group(name="reset", description=command_text("command.group.reset"))
        self._register_channel(root)
        self._register_mentions(root)
        self._register_dms(root)
        self._register_language(root)
        self._register_status(root)
        self._register_test(root)
        self._register_errors(root)
        tree.add_command(root)

    def _register_channel(self, root: app_commands.Group) -> None:
        channel_group = app_commands.Group(
            name="channel", description=command_text("command.group.channel"), parent=root
        )

        @channel_group.command(name="on", description=command_text("command.channel.on"))
        async def channel_on(interaction: discord.Interaction) -> None:
            if not guild_channel(interaction) or not can_manage(interaction):
                return await self.respond(interaction, "reply.guild_manager")
            perms = interaction.app_permissions
            if not (perms.view_channel and perms.send_messages and perms.embed_links):
                return await self.respond(interaction, "reply.bot_permissions")
            self.state.enable(interaction.channel_id, "guild", interaction.guild_id)
            await self.respond(interaction, "reply.channel_enabled")

        @channel_group.command(name="off", description=command_text("command.channel.off"))
        async def channel_off(interaction: discord.Interaction) -> None:
            if not guild_channel(interaction) or not can_manage(interaction):
                return await self.respond(interaction, "reply.manage_required")
            self.state.disable(interaction.channel_id)
            await self.respond(interaction, "reply.channel_disabled")

    def _register_mentions(self, root: app_commands.Group) -> None:
        mention_group = app_commands.Group(
            name="mention", description=command_text("command.group.mention"), parent=root
        )

        @mention_group.command(name="add", description=command_text("command.mention.add"))
        @app_commands.describe(user=command_text("command.option.user"))
        async def mention_add(
            interaction: discord.Interaction, user: discord.Member | None = None
        ) -> None:
            if not guild_channel(interaction):
                return await self.respond(interaction, "reply.guild_channel_required")
            target = user or interaction.user
            if target.id != interaction.user.id and not can_manage(interaction):
                return await self.respond(interaction, "reply.manage_other_users")
            if (
                target.bot
                or not isinstance(target, discord.Member)
                or not interaction.channel.permissions_for(target).view_channel
            ):
                return await self.respond(interaction, "reply.human_member_required")
            try:
                self.state.add_mention(interaction.channel_id, target.id)
            except RouteError as exc:
                return await self.respond(interaction, exc.key, **exc.values)
            await self.respond(interaction, "reply.mention_added", user_id=target.id)

        @mention_group.command(name="remove", description=command_text("command.mention.remove"))
        @app_commands.describe(user=command_text("command.option.user"))
        async def mention_remove(
            interaction: discord.Interaction, user: discord.Member | None = None
        ) -> None:
            if not guild_channel(interaction):
                return await self.respond(interaction, "reply.guild_channel_required")
            target = user or interaction.user
            if target.id != interaction.user.id and not can_manage(interaction):
                return await self.respond(interaction, "reply.manage_other_users")
            self.state.remove_mention(interaction.channel_id, target.id)
            await self.respond(interaction, "reply.mention_removed", user_id=target.id)

        @mention_group.command(name="list", description=command_text("command.mention.list"))
        async def mention_list(interaction: discord.Interaction) -> None:
            if not guild_channel(interaction):
                return await self.respond(interaction, "reply.guild_channel_required")
            ids = self.state.mention_ids(interaction.channel_id)
            users = (
                " ".join(f"<@{uid}>" for uid in ids)
                if ids
                else self.message(interaction, "value.none")
            )
            await self.respond(interaction, "reply.mention_list", count=len(ids), users=users)

    def _register_dms(self, root: app_commands.Group) -> None:
        dm_group = app_commands.Group(
            name="dm", description=command_text("command.group.dm"), parent=root
        )

        @dm_group.command(name="on", description=command_text("command.dm.on"))
        async def dm_on(interaction: discord.Interaction) -> None:
            if self.state.dm_route(interaction.user.id):
                return await self.respond(interaction, "reply.dm_already_enabled")
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                channel = await interaction.user.create_dm()
                await channel.send(
                    self.message(interaction, "reply.dm_confirmation"), allowed_mentions=NO_MENTIONS
                )
            except discord.HTTPException:
                return await self.respond(interaction, "reply.dm_unavailable")
            self.state.enable(channel.id, "dm", interaction.user.id)
            await self.respond(interaction, "reply.dm_enabled")

        @dm_group.command(name="off", description=command_text("command.dm.off"))
        async def dm_off(interaction: discord.Interaction) -> None:
            route = self.state.dm_route(interaction.user.id)
            if route:
                self.state.disable(route["channel_id"])
            await self.respond(interaction, "reply.dm_disabled")

    def _register_language(self, root: app_commands.Group) -> None:
        @root.command(name="language", description=command_text("command.language"))
        @app_commands.describe(
            value=command_text("command.option.value"), scope=command_text("command.option.scope")
        )
        @app_commands.choices(
            value=[
                app_commands.Choice(name=LANGUAGE_NAMES[code], value=code)
                for code in SUPPORTED_LANGUAGES
            ],
            scope=[
                app_commands.Choice(name=command_text("command.scope.me"), value="me"),
                app_commands.Choice(name=command_text("command.scope.channel"), value="channel"),
            ],
        )
        async def language(interaction: discord.Interaction, value: str, scope: str = "me") -> None:
            if value not in SUPPORTED_LANGUAGES:
                return await self.respond(interaction, "reply.language_invalid")
            if scope not in ("me", "channel"):
                return await self.respond(interaction, "reply.scope_invalid")
            if scope == "channel":
                if not guild_channel(interaction) or not can_manage(interaction):
                    return await self.respond(interaction, "reply.guild_manager")
                try:
                    self.state.set_channel_language(interaction.channel_id, value)
                except RouteError as exc:
                    return await self.respond(interaction, exc.key, **exc.values)
                await self.respond(
                    interaction, "reply.language_channel", language=LANGUAGE_NAMES[value]
                )
            else:
                self.state.set_user_language(interaction.user.id, value)
                # The confirmation uses the newly selected personal language.
                await self.respond(interaction, "reply.language_me", language=LANGUAGE_NAMES[value])

    def _register_status(self, root: app_commands.Group) -> None:
        @root.command(name="status", description=command_text("command.status"))
        async def status(interaction: discord.Interaction) -> None:
            source = self.state.source(self.runner.key)
            last = source.get("last_success_at")
            health_key = (
                "value.health_error"
                if source.get("last_error")
                else "value.health_ok"
                if last
                else "value.health_initializing"
            )
            message = self.message(
                interaction,
                "reply.status",
                username=self.config.username,
                source=self.message(
                    interaction,
                    "value.source_tracker" if self.config.source == "tracker" else "value.source_x",
                ),
                seconds=self.config.poll_seconds,
                last=f"<t:{int(last)}:F> (<t:{int(last)}:R>)"
                if last
                else self.message(interaction, "value.not_checked"),
                health=self.message(interaction, health_key),
                dm=self.message(
                    interaction,
                    "value.on" if self.state.dm_route(interaction.user.id) else "value.off",
                ),
                language=LANGUAGE_NAMES[self.user_language(interaction)],
            )
            if guild_channel(interaction):
                enabled = bool(self.state.get_route(interaction.channel_id))
                subscribed = str(interaction.user.id) in self.state.mention_ids(
                    interaction.channel_id
                )
                message += self.message(
                    interaction,
                    "reply.status_channel",
                    enabled=self.message(interaction, "value.on" if enabled else "value.off"),
                    subscribed=self.message(interaction, "value.on" if subscribed else "value.off"),
                    language=LANGUAGE_NAMES[
                        self.state.language_for(
                            interaction.channel_id, self.config.default_language
                        )
                    ],
                )
            await reply(interaction, message)

    def _register_test(self, root: app_commands.Group) -> None:
        @root.command(name="test", description=command_text("command.test"))
        @app_commands.describe(
            dm=command_text("command.option.dm"), ping_me=command_text("command.option.ping_me")
        )
        async def test(
            interaction: discord.Interaction, dm: bool = False, ping_me: bool = False
        ) -> None:
            if dm or interaction.guild_id is None:
                if ping_me:
                    return await self.respond(interaction, "reply.ghost_no_dm")
            else:
                if not guild_channel(interaction) or not can_manage(interaction):
                    return await self.respond(interaction, "reply.test_manager")
                if not self.state.get_route(interaction.channel_id):
                    return await self.respond(interaction, "reply.channel_required")
                if ping_me and str(interaction.user.id) not in self.state.mention_ids(
                    interaction.channel_id
                ):
                    return await self.respond(interaction, "reply.ghost_register_first")
            await interaction.response.defer(ephemeral=True, thinking=True)
            language = (
                self.user_language(interaction)
                if dm or interaction.guild_id is None
                else self.state.language_for(interaction.channel_id, self.config.default_language)
            )
            post, translation = sample_notification(language)
            try:
                if dm or interaction.guild_id is None:
                    dest = await interaction.user.create_dm()
                    await self.runner.send_embed(
                        dest.id,
                        post,
                        translation,
                        time.time(),
                        language=self.user_language(interaction),
                    )
                else:
                    await self.runner.send_embed(
                        interaction.channel_id, post, translation, time.time()
                    )
                    if ping_me:
                        self.state.test_ghost(
                            interaction.channel_id, "demo:" + post.id, interaction.user.id
                        )
            except (discord.HTTPException, HttpError, DeliveryError):
                return await self.respond(interaction, "reply.test_failed")
            message = self.message(interaction, "reply.test_sent")
            if ping_me:
                message += self.message(interaction, "reply.test_ghost_queued")
            await reply(interaction, message)

    def _register_errors(self, root: app_commands.Group) -> None:
        @root.error
        async def command_error(
            interaction: discord.Interaction, error: app_commands.AppCommandError
        ) -> None:
            LOG.warning("Slash command failed: %s", type(error).__name__)
            with suppress(discord.HTTPException):
                await self.respond(interaction, "reply.command_error")
