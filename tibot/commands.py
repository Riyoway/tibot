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
from .sources import SourceError
from .ui import ERROR_COLOR, NO_MENTIONS, SUCCESS_COLOR, help_embed, notice, reply

LOG = logging.getLogger("tibot")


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
        success = {
            "reply.channel_enabled",
            "reply.channel_disabled",
            "reply.mention_added",
            "reply.mention_removed",
            "reply.dm_enabled",
            "reply.dm_disabled",
            "reply.language_me",
            "reply.language_channel",
        }
        error = {
            "reply.guild_manager",
            "reply.manage_required",
            "reply.bot_permissions",
            "reply.guild_channel_required",
            "reply.manage_other_users",
            "reply.human_member_required",
            "reply.channel_required",
            "reply.mention_limit",
            "reply.dm_unavailable",
            "reply.language_invalid",
            "reply.scope_invalid",
            "reply.mention_no_dm",
            "reply.test_manager",
            "reply.mention_register_first",
            "reply.test_failed",
            "reply.command_error",
            "reply.sample_unavailable",
        }
        color = SUCCESS_COLOR if key in success else ERROR_COLOR if key in error else None
        message = self.message(interaction, key, **values)
        await reply(interaction, notice(message, color=color) if color is not None else message)

    def register(self, tree: app_commands.CommandTree) -> None:
        root = app_commands.Group(name="tibot", description=command_text("command.group.reset"))
        self._register_channel(root)
        self._register_mentions(root)
        self._register_dms(root)
        self._register_language(root)
        self._register_status(root)
        self._register_test(root)
        self._register_help(root)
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
                    embed=notice(
                        self.message(interaction, "reply.dm_confirmation"), color=SUCCESS_COLOR
                    ),
                    allowed_mentions=NO_MENTIONS,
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
            language = self.user_language(interaction)

            def label(key: str) -> str:
                return text(key, language)

            embed = notice(
                label(health_key),
                title=f"tibot | {label('status.title')}",
                color=ERROR_COLOR
                if source.get("last_error")
                else SUCCESS_COLOR
                if last
                else 0x5865F2,
            )

            def field(key: str, value: str, *, inline: bool = True) -> None:
                embed.add_field(name=label("status." + key), value=value, inline=inline)

            source_name = label(
                "value.source_tracker" if self.config.source == "tracker" else "value.source_x"
            )
            field("source", f"@{self.config.username}\n{source_name}", inline=False)
            field("interval", f"{self.config.poll_seconds}s")
            field("last", f"<t:{int(last)}:R>" if last else label("value.not_checked"))
            field(
                "dm", label("value.on" if self.state.dm_route(interaction.user.id) else "value.off")
            )
            field("language", LANGUAGE_NAMES[language])
            if guild_channel(interaction):
                enabled = bool(self.state.get_route(interaction.channel_id))
                subscribed = str(interaction.user.id) in self.state.mention_ids(
                    interaction.channel_id
                )
                field("channel", label("value.on" if enabled else "value.off"))
                field("mentions", label("value.on" if subscribed else "value.off"))
                field(
                    "channel_language",
                    LANGUAGE_NAMES[
                        self.state.language_for(
                            interaction.channel_id, self.config.default_language
                        )
                    ],
                )
            await reply(interaction, embed)

    def _register_help(self, root: app_commands.Group) -> None:
        @root.command(name="help", description=command_text("command.help"))
        async def help_command(interaction: discord.Interaction) -> None:
            await reply(interaction, help_embed(self.user_language(interaction)))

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
                    return await self.respond(interaction, "reply.mention_no_dm")
            else:
                if not guild_channel(interaction) or not can_manage(interaction):
                    return await self.respond(interaction, "reply.test_manager")
                if not self.state.get_route(interaction.channel_id):
                    return await self.respond(interaction, "reply.channel_required")
                if ping_me and str(interaction.user.id) not in self.state.mention_ids(
                    interaction.channel_id
                ):
                    return await self.respond(interaction, "reply.mention_register_first")
            await interaction.response.defer(ephemeral=True, thinking=True)
            language = (
                self.user_language(interaction)
                if dm or interaction.guild_id is None
                else self.state.language_for(interaction.channel_id, self.config.default_language)
            )
            try:
                post, translation = await self.runner.latest_sample(language)
            except (HttpError, SourceError):
                return await self.respond(interaction, "reply.sample_unavailable")
            if ping_me and str(interaction.user.id) not in self.state.mention_ids(
                interaction.channel_id
            ):
                return await self.respond(interaction, "reply.mention_register_first")
            try:
                if dm or interaction.guild_id is None:
                    dest = await interaction.user.create_dm()
                    await self.runner.send_embed(
                        dest.id,
                        post,
                        translation,
                        time.time(),
                        language=language,
                        sample=True,
                    )
                else:
                    await self.runner.send_embed(
                        interaction.channel_id,
                        post,
                        translation,
                        time.time(),
                        language=language,
                        sample=True,
                        mention_user_ids=(str(interaction.user.id),) if ping_me else (),
                    )
            except (discord.HTTPException, HttpError, DeliveryError):
                return await self.respond(interaction, "reply.test_failed")
            message = self.message(interaction, "reply.test_sent")
            if ping_me:
                message += self.message(interaction, "reply.test_mention_sent")
            await reply(interaction, notice(message, color=SUCCESS_COLOR))

    def _register_errors(self, root: app_commands.Group) -> None:
        @root.error
        async def command_error(
            interaction: discord.Interaction, error: app_commands.AppCommandError
        ) -> None:
            LOG.warning("Slash command failed: %s", type(error).__name__)
            with suppress(discord.HTTPException):
                await self.respond(interaction, "reply.command_error")
