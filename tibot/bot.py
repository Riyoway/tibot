"""Discord connection, command synchronization, and polling-task lifecycle."""

from __future__ import annotations

import asyncio
import logging
import signal
from contextlib import suppress

import discord
from discord import app_commands

from .commands import NO_MENTIONS, CommandTranslator, ResetCommands
from .commands import command_text as command_text
from .commands import reply as reply
from .config import Config
from .http import HttpClient
from .multidelivery import MultiRunner
from .routes import Routes
from .samples import sample_notification
from .sources import TrackerSource, XSource
from .translation import Translator
from .ui import TranslationView

LOG = logging.getLogger("tibot")

# Preserve the existing sample helper import while sharing its implementation.
demo = sample_notification


class TrackerClient(discord.Client):
    def __init__(
        self,
        config: Config,
        state: Routes,
        source: XSource | TrackerSource,
        translator: Translator,
        http: HttpClient,
    ) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(intents=intents, allowed_mentions=NO_MENTIONS)
        self.config = config
        self.state = state
        self.runner = MultiRunner(config, state, source, translator, http)
        self.tree = app_commands.CommandTree(self)
        self.poll_task: asyncio.Task[None] | None = None
        self.register_commands()

    async def setup_hook(self) -> None:
        # Old .env defaults may be imported once, but only for a real guild text channel.
        if not self.state.has_imported_legacy():
            guild_id = None
            if self.config.discord_channel_id:
                try:
                    channel = await self.fetch_channel(int(self.config.discord_channel_id))
                    if isinstance(channel, discord.TextChannel):
                        guild_id = channel.guild.id
                except discord.HTTPException:
                    LOG.warning("Legacy channel unavailable; use /tibot channel on to register it.")
            self.state.import_legacy(self.config, guild_id)
        self.add_view(TranslationView(self.runner))
        await self.tree.set_translator(CommandTranslator())
        commands = await self.tree.sync()
        LOG.info("Registered %s global application command(s)", len(commands))
        self.poll_task = asyncio.create_task(self.poll_when_ready(), name="tibot-poll")

    async def poll_when_ready(self) -> None:
        await self.wait_until_ready()
        try:
            await self.runner.run()
        except asyncio.CancelledError:
            raise
        except Exception:
            LOG.exception("Polling stopped unexpectedly; closing bot for restart.")
            # Avoid awaiting/cancelling the current task inside close().
            asyncio.create_task(self.close())
            raise

    async def close(self) -> None:
        if self.poll_task is not None and self.poll_task is not asyncio.current_task():
            self.poll_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self.poll_task
            self.poll_task = None
        await super().close()

    async def on_ready(self) -> None:
        LOG.info("Discord connected as bot %s", self.user.id if self.user else "unknown")

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        for route in self.state.all_routes():
            if route["kind"] == "guild" and route["owner_id"] == str(guild.id):
                self.state.disable(route["channel_id"])

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        self.state.disable(channel.id)

    def register_commands(self) -> None:
        ResetCommands(self.config, self.state, self.runner).register(self.tree)


async def run_gateway(
    config: Config,
    source: XSource | TrackerSource,
    translator: Translator,
    http: HttpClient,
) -> None:
    state = Routes(config.data_dir)
    client = TrackerClient(config, state, source, translator, http)
    loop = asyncio.get_running_loop()
    for name in ("SIGINT", "SIGTERM"):
        if hasattr(signal, name):
            try:
                loop.add_signal_handler(
                    getattr(signal, name), lambda: asyncio.create_task(client.close())
                )
            except (NotImplementedError, RuntimeError):
                pass
    try:
        async with client:
            await client.start(config.discord_bot_token)
    finally:
        state.close()
