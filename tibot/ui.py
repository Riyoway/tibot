"""Native Discord embeds and persistent translation interactions."""

from __future__ import annotations

import discord

from .delivery import EMBED_COLOR, TRANSLATE_CUSTOM_ID, _truncate, escape_remote_text
from .i18n import LANGUAGE_NAMES, SUPPORTED_LANGUAGES, text
from .models import Post
from .multidelivery import MultiRunner

NO_MENTIONS = discord.AllowedMentions.none()
ERROR_COLOR = 0xED4245
SUCCESS_COLOR = 0x57F287


def notice(message: str, *, title: str | None = None, color: int = EMBED_COLOR) -> discord.Embed:
    return discord.Embed(title=title, description=message, color=color)


async def reply(
    interaction: discord.Interaction,
    message: str | discord.Embed,
    *,
    view: discord.ui.View | None = None,
) -> None:
    embed = notice(message) if isinstance(message, str) else message
    kwargs = {"embed": embed, "ephemeral": True, "allowed_mentions": NO_MENTIONS}
    if view is not None:
        kwargs["view"] = view
    if interaction.response.is_done():
        await interaction.followup.send(**kwargs)
    else:
        await interaction.response.send_message(**kwargs)


def help_embed(language: str) -> discord.Embed:
    embed = notice(text("help.description", language), title=text("help.title", language))
    examples = {
        "mention.add": "mention add [user]",
        "mention.remove": "mention remove [user]",
        "language": "language value:ja [scope:me|channel]",
        "test": "test [dm] [ping_me]",
    }
    for group, commands in (
        ("channel", ("channel.on", "channel.off")),
        ("mention", ("mention.add", "mention.remove", "mention.list")),
        ("dm", ("dm.on", "dm.off")),
        ("settings", ("language", "status", "test", "help")),
    ):
        lines = [
            f"**`/tibot {examples.get(command, command.replace('.', ' '))}`**\n{text('command.' + command, language)}"
            for command in commands
        ]
        embed.add_field(
            name=text("help." + group, language), value="\n\n".join(lines), inline=False
        )
    return embed


class LanguageSelect(discord.ui.Select):
    def __init__(self, runner: MultiRunner, post: Post, user_id: int, language: str) -> None:
        super().__init__(
            placeholder=text("translate.choose", language),
            options=[
                discord.SelectOption(label=LANGUAGE_NAMES[code], value=code)
                for code in SUPPORTED_LANGUAGES
            ],
        )
        self.runner, self.post, self.user_id, self.language = runner, post, user_id, language

    async def callback(self, interaction: discord.Interaction) -> None:
        if interaction.user.id != self.user_id:
            return
        target = self.values[0]
        if target not in SUPPORTED_LANGUAGES:
            return await reply(
                interaction,
                notice(text("reply.language_invalid", self.language), color=ERROR_COLOR),
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        translated = await self.runner.translate_post(self.post, target)
        original = (
            translated.provider == "none"
            or translated.failed
            or not translated.matches(self.runner.config.translation_provider, target)
        )
        content = self.post.text if original else translated.text
        embed = notice(
            _truncate(escape_remote_text(content), 3900, target),
            title=text("embed.original" if original else "embed.translation_heading", target),
        )
        embed.url = self.post.url
        if translated.failed:
            embed.set_footer(text=text("embed.translation_failed", target))
        await reply(interaction, embed)


class TranslationView(discord.ui.View):
    """One global persistent handler for raw REST notification buttons."""

    def __init__(self, runner: MultiRunner) -> None:
        super().__init__(timeout=None)
        self.runner = runner

    @discord.ui.button(
        label="Translate", style=discord.ButtonStyle.secondary, custom_id=TRANSLATE_CUSTOM_ID
    )
    async def translate(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        language = self.runner.state.user_language(
            interaction.user.id, self.runner.config.default_language
        )
        if self.runner.config.translation_provider == "none":
            return await reply(
                interaction, notice(text("translate.disabled", language), color=ERROR_COLOR)
            )
        message = interaction.message
        post = (
            self.runner.state.notification_post(interaction.channel_id, message.id)
            if message
            else None
        )
        if post is None:
            return await reply(
                interaction, notice(text("translate.unavailable", language), color=ERROR_COLOR)
            )
        view = discord.ui.View(timeout=180)
        view.add_item(LanguageSelect(self.runner, post, interaction.user.id, language))
        await reply(
            interaction,
            notice(text("translate.choose", language), title=text("translate.title", language)),
            view=view,
        )
