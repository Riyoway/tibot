"""Command-line entry points for local inspection and the Discord Gateway bot."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sqlite3
import sys
import time
from dataclasses import replace
from pathlib import Path

from .config import Config, ConfigError
from .delivery import DeliveryError, DiscordNotifier
from .http import HttpClient, HttpError
from .i18n import SUPPORTED_LANGUAGES
from .models import Translation
from .samples import latest_post, sample_notification
from .samples import sample_post as sample_post
from .sources import SourceError, TrackerSource, XSource
from .state import matches, process_lock, read_status
from .translation import TranslationError, Translator


def print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tibot",
        description="Multilingual Discord notifications for Tibo's reset-related X posts.",
    )
    parser.add_argument(
        "--env-file", type=Path, default=Path(".env"), help="Config file (default: .env)"
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=("run", "preview", "check", "status", "test-alert"),
    )
    parser.add_argument(
        "--language", choices=SUPPORTED_LANGUAGES, help="Language for offline preview (default: en)"
    )
    args = parser.parse_args(argv)
    if args.language is not None and args.command != "preview":
        parser.error(
            "--language is for preview; use DEFAULT_LANGUAGE or /tibot language for live settings"
        )
    return args


def _configure_logging() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)sZ %(levelname)s %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    logging.Formatter.converter = time.gmtime


def _preview(language: str) -> int:
    # No .env, credentials, network, or state reads in offline preview.
    config = replace(Config(), discord_channel_id="000000000000000000", default_language=language)
    post, translation = sample_notification(language)
    payload = DiscordNotifier(config, None).build_payload(
        post,
        translation,
        ping=False,
        detected_at=time.time(),
    )
    payload.pop("content", None)
    print_json(payload)
    return 0


def _check_source(config: Config, source: XSource | TrackerSource) -> int:
    config.validate(source=True)
    # A source read can incur X API read charges; it sends nothing and
    # never changes the live cursor or the notification database.
    batch = source.fetch(None, {}, initial=True)
    print_json(
        {
            "source": config.source,
            "scope": "author timeline"
            if config.source == "x"
            else "curated announcement feed (incomplete)",
            "posts_returned": len(batch.posts),
            "matches": [
                {"id": post.id, "url": post.url, "text": post.text, "created_at": post.created_at}
                for post in batch.posts
                if matches(post.text, config.keywords)
            ],
            "sent": False,
        }
    )
    return 0


def _test_alert(config: Config, client: HttpClient, source: XSource | TrackerSource) -> int:
    config.validate(gateway=True)
    if not config.discord_channel_id:
        raise ConfigError("Use /tibot test, or set DISCORD_CHANNEL_ID for CLI testing")
    notifier = DiscordNotifier(config, client)
    # Legacy CLI test never pings; use slash commands for Ghost Ping tests.
    notifier.check_access()
    config.validate(source=True, translation=True)
    post = latest_post(source, {})
    try:
        translator = Translator(
            config,
            HttpClient(
                config.user_agent, timeout=5 if config.translation_provider == "mymemory" else 60
            ),
        )
        translation = translator.translate(post, config.default_language)
    except (HttpError, TranslationError):
        translation = Translation("", "none", target_language=config.default_language)
    message_id = notifier.send(post, translation, ping=False, sample=True, detected_at=time.time())
    print_json(
        {
            "sent": True,
            "type": "test",
            "channel_id": config.discord_channel_id,
            "message_id": message_id,
        }
    )
    return 0


def _run(config: Config, source: XSource | TrackerSource) -> int:
    config.validate(source=True, translation=True, gateway=True)
    try:
        from .bot import run_gateway
    except ImportError as exc:
        raise ConfigError(
            "Install dependencies first: python -m pip install -r requirements.txt"
        ) from exc
    with process_lock(config.data_dir):
        translator = Translator(
            config,
            HttpClient(
                config.user_agent, timeout=5 if config.translation_provider == "mymemory" else 60
            ),
        )
        logging.info(
            "Starting @%s (%s), poll every %ss", config.username, config.source, config.poll_seconds
        )
        try:
            asyncio.run(
                run_gateway(config, source, translator, HttpClient(config.user_agent, timeout=10))
            )
        except KeyboardInterrupt:
            pass
    return 0


def _execute(args: argparse.Namespace) -> int:
    if args.command == "preview":
        return _preview(args.language or "en")

    config = Config.from_env(args.env_file)
    if args.command == "status":
        status = read_status(config.data_dir, config.poll_seconds)
        print_json(status)
        return 0 if status["running"] else 1

    client = HttpClient(config.user_agent)
    source = XSource(config, client) if config.source == "x" else TrackerSource(config, client)
    if args.command == "check":
        return _check_source(config, source)
    if args.command == "test-alert":
        return _test_alert(config, client, source)
    return _run(config, source)


def main(argv: list[str] | None = None) -> int:
    args = _parse_arguments(argv)
    _configure_logging()
    try:
        return _execute(args)
    except (ConfigError, HttpError, SourceError, DeliveryError, TranslationError) as exc:
        logging.error("%s", str(exc))
        return 2
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        # Filesystem/driver errors should not leak arbitrary data or credentials.
        logging.error(
            "Tracker could not continue (%s). Check file access and whether another instance is running.",
            type(exc).__name__,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
