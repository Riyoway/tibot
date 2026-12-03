"""Persistent Discord subscriptions and a shared, transactional polling cursor."""

from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Literal, cast

from .config import Config
from .i18n import SUPPORTED_LANGUAGES, normalize_locale, resolve_locale, text
from .models import Batch, GhostJobRecord, Post, RouteRecord, Translation
from .state import State, matches, post_epoch

MAX_MENTIONS = 50


class RouteError(ValueError):
    """A stable message key that the command layer can localize."""

    def __init__(self, key: str, **values: object) -> None:
        self.key = key
        self.values = values
        super().__init__(text(key, "en", **values))


class Routes(State):
    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS routes (
                channel_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL CHECK(kind IN ('guild','dm')),
                owner_id TEXT NOT NULL,
                subscribed_at REAL NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS dm_owner ON routes(owner_id) WHERE kind='dm';
            CREATE TABLE IF NOT EXISTS mentions (
                channel_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                PRIMARY KEY(channel_id,user_id)
            );
            CREATE TABLE IF NOT EXISTS ghost_jobs (
                channel_id TEXT NOT NULL,
                post_key TEXT NOT NULL,
                users_json TEXT NOT NULL,
                phase TEXT NOT NULL,
                message_id TEXT,
                due REAL NOT NULL,
                PRIMARY KEY(channel_id,post_key)
            );
            CREATE TABLE IF NOT EXISTS notification_posts (
                channel_id TEXT NOT NULL,
                message_id TEXT NOT NULL,
                post_json TEXT NOT NULL,
                PRIMARY KEY(channel_id, message_id)
            );
            CREATE TABLE IF NOT EXISTS bot_settings (key TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS language_preferences (
                scope TEXT NOT NULL CHECK(scope IN ('user','channel')),
                subject_id TEXT NOT NULL,
                language TEXT NOT NULL,
                PRIMARY KEY(scope,subject_id)
            );
        """)
        self.db.commit()
        # If a crash occurred after submitting a ping but before persisting the
        # message ID, do not send it again. Known IDs are still cleaned up.
        with self.db:
            self.db.execute("DELETE FROM ghost_jobs WHERE phase='inflight'")

    def get_route(self, channel_id: str | int) -> RouteRecord | None:
        row = self.db.execute(
            "SELECT * FROM routes WHERE channel_id=?", (str(channel_id),)
        ).fetchone()
        return cast(RouteRecord, dict(row)) if row else None

    def all_routes(self) -> list[RouteRecord]:
        rows = self.db.execute("SELECT * FROM routes ORDER BY channel_id")
        return [cast(RouteRecord, dict(row)) for row in rows]

    def dm_route(self, user_id: str | int) -> RouteRecord | None:
        row = self.db.execute(
            "SELECT * FROM routes WHERE kind='dm' AND owner_id=?", (str(user_id),)
        ).fetchone()
        return cast(RouteRecord, dict(row)) if row else None

    def _language(
        self,
        scope: Literal["user", "channel"],
        subject_id: str | int,
        default: str,
    ) -> str:
        row = self.db.execute(
            "SELECT language FROM language_preferences WHERE scope=? AND subject_id=?",
            (scope, str(subject_id)),
        ).fetchone()
        return normalize_locale(row["language"] if row else default, normalize_locale(default))

    def user_language(self, user_id: str | int, default: str = "en") -> str:
        return self._language("user", user_id, default)

    def language_for(self, channel_id: str | int, default: str = "en") -> str:
        route = self.get_route(channel_id)
        if route and route["kind"] == "dm":
            return self.user_language(route["owner_id"], default)
        return self._language("channel", channel_id, default)

    def _set_language(
        self,
        scope: Literal["user", "channel"],
        subject_id: str | int,
        language: str,
    ) -> None:
        # Reject unsupported settings instead of silently storing a fallback.
        if language not in SUPPORTED_LANGUAGES:
            raise RouteError("reply.language_invalid")
        with self.db:
            self.db.execute(
                """
                INSERT INTO language_preferences VALUES (?, ?, ?)
                ON CONFLICT(scope, subject_id) DO UPDATE SET language=excluded.language
                """,
                (scope, str(subject_id), language),
            )

    def set_user_language(self, user_id: str | int, language: str) -> None:
        self._set_language("user", user_id, language)

    def set_channel_language(self, channel_id: str | int, language: str) -> None:
        route = self.get_route(channel_id)
        if not route or route["kind"] != "guild":
            raise RouteError("reply.channel_required")
        self._set_language("channel", channel_id, language)

    def enable(
        self,
        channel_id: str | int,
        kind: Literal["guild", "dm"],
        owner_id: str | int,
        *,
        now: float | None = None,
    ) -> bool:
        channel_id, owner_id = str(channel_id), str(owner_id)
        with self.db:
            result = self.db.execute(
                "INSERT OR IGNORE INTO routes VALUES (?, ?, ?, ?)",
                (channel_id, kind, owner_id, time.time() if now is None else now),
            )
            return bool(result.rowcount)

    def disable(self, channel_id: str | int) -> None:
        channel_id = str(channel_id)
        with self.db:
            self.db.execute("DELETE FROM routes WHERE channel_id=?", (channel_id,))
            self.db.execute("DELETE FROM mentions WHERE channel_id=?", (channel_id,))
            self.db.execute(
                "DELETE FROM deliveries WHERE channel_id=? AND status='pending'", (channel_id,)
            )
            self.db.execute("DELETE FROM delivery_limits WHERE channel_id=?", (channel_id,))
            # Already sent temporary messages must still be removed.
            self.db.execute(
                "DELETE FROM ghost_jobs WHERE channel_id=? AND phase='ready'", (channel_id,)
            )

    def mention_ids(self, channel_id: str | int) -> list[str]:
        rows = self.db.execute(
            "SELECT user_id FROM mentions WHERE channel_id=? ORDER BY user_id",
            (str(channel_id),),
        )
        return [row["user_id"] for row in rows]

    def add_mention(self, channel_id: str | int, user_id: str | int) -> bool:
        channel_id, user_id = str(channel_id), str(user_id)
        route = self.get_route(channel_id)
        if not route or route["kind"] != "guild":
            raise RouteError("reply.channel_required")
        with self.db:
            ids = self.mention_ids(channel_id)
            if user_id in ids:
                return False
            if len(ids) >= MAX_MENTIONS:
                raise RouteError("reply.mention_limit", limit=MAX_MENTIONS)
            self.db.execute("INSERT INTO mentions VALUES(?,?)", (channel_id, user_id))
            return True

    def remove_mention(self, channel_id: str | int, user_id: str | int) -> None:
        with self.db:
            self.db.execute(
                "DELETE FROM mentions WHERE channel_id=? AND user_id=?",
                (str(channel_id), str(user_id)),
            )

    def has_imported_legacy(self) -> bool:
        row = self.db.execute("SELECT 1 FROM bot_settings WHERE key='legacy_imported'").fetchone()
        return row is not None

    def import_legacy(self, config: Config, guild_id: str | int | None = None) -> None:
        # Optional .env defaults are imported only once, never undoing a slash
        # command. Legacy role IDs are intentionally not imported.
        if self.has_imported_legacy():
            return
        if config.discord_channel_id and guild_id is not None:
            self.enable(config.discord_channel_id, "guild", guild_id)
            for uid in config.mention_user_ids[:MAX_MENTIONS]:
                self.add_mention(config.discord_channel_id, uid)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO bot_settings VALUES('legacy_imported')")

    def ingest_routes(
        self,
        source_key: str,
        batch: Batch,
        keywords: tuple[str, ...],
        *,
        now: float | None = None,
    ) -> int:
        now = time.time() if now is None else now
        count = 0
        with self.db:
            previous = self.source(source_key)
            initial = not previous["initialized"]
            baseline = now if initial else cast(float, previous["baseline_at"])
            routes = self.all_routes()
            if not initial:
                for post in batch.posts:
                    if not matches(post.text, keywords) or post_epoch(post) <= baseline:
                        continue
                    raw = json.dumps(asdict(post), ensure_ascii=False)
                    for route in routes:
                        if post_epoch(post) <= route["subscribed_at"]:
                            continue
                        channel_id = route["channel_id"]
                        result = self.db.execute(
                            """
                            INSERT OR IGNORE INTO deliveries
                                (channel_id, post_key, post_json, status, queued_at)
                            VALUES (?, ?, ?, 'pending', ?)
                            """,
                            (channel_id, post.key, raw, now),
                        )
                        count += result.rowcount
                        if not result.rowcount:
                            old = self.db.execute(
                                """
                                SELECT post_json, status FROM deliveries
                                WHERE channel_id=? AND post_key=?
                                """,
                                (channel_id, post.key),
                            ).fetchone()
                            if old["status"] == "pending" and int(post.id) > int(
                                json.loads(old["post_json"])["id"]
                            ):
                                self.db.execute(
                                    """
                                    UPDATE deliveries SET post_json=?, translation_json=NULL
                                    WHERE channel_id=? AND post_key=?
                                    """,
                                    (raw, channel_id, post.key),
                                )
            self.db.execute(
                """
                INSERT INTO sources
                    (source_key, initialized, cursor, metadata, baseline_at,
                     last_success_at, last_error)
                VALUES (?, 1, ?, ?, ?, ?, NULL)
                ON CONFLICT(source_key) DO UPDATE SET
                    initialized=1,
                    cursor=excluded.cursor,
                    metadata=excluded.metadata,
                    baseline_at=excluded.baseline_at,
                    last_success_at=excluded.last_success_at,
                    last_error=NULL
                """,
                (source_key, batch.cursor, json.dumps(batch.metadata), baseline, now),
            )
        return count

    def remember_notification(self, channel_id: str | int, message_id: str, post: Post) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO notification_posts VALUES (?, ?, ?)",
                (str(channel_id), message_id, json.dumps(asdict(post), ensure_ascii=False)),
            )

    def notification_post(self, channel_id: str | int, message_id: str | int) -> Post | None:
        row = self.db.execute(
            "SELECT post_json FROM notification_posts WHERE channel_id=? AND message_id=?",
            (str(channel_id), str(message_id)),
        ).fetchone()
        return Post(**json.loads(row["post_json"])) if row else None

    def shared_translation(
        self, post: Post, provider: str, target_language: str = "ja"
    ) -> Translation | None:
        target = resolve_locale(target_language)
        if target is None:
            return None
        raw = json.dumps(asdict(post), ensure_ascii=False)
        rows = self.db.execute(
            """
            SELECT translation_json FROM deliveries
            WHERE post_key=? AND post_json=? AND translation_json IS NOT NULL
            """,
            (post.key, raw),
        )
        for row in rows:
            value = Translation(**json.loads(row["translation_json"]))
            if value.matches(provider, target):
                return value
        return None

    def complete_alert(self, channel_id: str, post_key: str, message_id: str) -> None:
        with self.db:
            updated = self.db.execute(
                """
                UPDATE deliveries SET status='sent', message_id=?, sent_at=?, last_error=NULL
                WHERE channel_id=? AND post_key=? AND status='pending'
                """,
                (message_id, time.time(), channel_id, post_key),
            )
            route = self.get_route(channel_id)
            ids = self.mention_ids(channel_id) if route and route["kind"] == "guild" else []
            if updated.rowcount and ids:
                self.db.execute(
                    "INSERT OR IGNORE INTO ghost_jobs VALUES (?, ?, ?, 'ready', NULL, ?)",
                    (channel_id, post_key, json.dumps(ids), time.time()),
                )

    def test_ghost(self, channel_id: str | int, key: str, user_id: str | int) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO ghost_jobs VALUES (?, ?, ?, 'ready', NULL, ?)",
                (str(channel_id), key, json.dumps([str(user_id)]), time.time()),
            )

    def ghosts(self, *, now: float | None = None) -> list[GhostJobRecord]:
        rows = self.db.execute(
            """
            SELECT * FROM ghost_jobs
            WHERE phase IN ('ready', 'delete') AND due<=?
            ORDER BY due LIMIT 100
            """,
            (time.time() if now is None else now,),
        )
        return [cast(GhostJobRecord, dict(row)) for row in rows]

    def ghost_update(
        self,
        job: GhostJobRecord,
        phase: Literal["ready", "inflight", "delete", "done"],
        *,
        message_id: str | None = None,
        delay: float = 0,
    ) -> None:
        with self.db:
            if phase == "done":
                self.db.execute(
                    "DELETE FROM ghost_jobs WHERE channel_id=? AND post_key=?",
                    (job["channel_id"], job["post_key"]),
                )
            else:
                self.db.execute(
                    """
                    UPDATE ghost_jobs SET phase=?, message_id=?, due=?
                    WHERE channel_id=? AND post_key=?
                    """,
                    (phase, message_id, time.time() + delay, job["channel_id"], job["post_key"]),
                )
