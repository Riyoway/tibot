"""Durable outbox. Source cursors and queued notifications commit together."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from .models import Batch, PendingDeliveryRecord, Post, SourceStateRecord, Translation
from .reset_context import CONTEXT_MAX_AGE, CONTEXT_MAX_POSTS, bind_reset_context, post_analysis
from .reset_mechanisms import is_explicitly_unrelated_reset


def matches(text: str, keywords: tuple[str, ...]) -> bool:
    folded = text.casefold()
    return any(term.casefold() in folded for term in keywords if term)


def matches_post(post: Post, keywords: tuple[str, ...]) -> bool:
    custom_keywords = tuple(term for term in keywords if term.casefold() != "reset")
    if matches(post.text, custom_keywords):
        return True
    if not any(term.casefold() == "reset" for term in keywords):
        return False
    if is_explicitly_unrelated_reset(post.text):
        return False
    # The default monitor follows usage-reset effects even without the literal
    # word. Questions and uncertain reset posts still keep their neutral alert.
    return matches(post.text, ("reset",)) or any(
        signal.phase != "unknown" for signal in post_analysis(post).signals
    )


def post_epoch(post: Post) -> float:
    return datetime.fromisoformat(post.created_at.replace("Z", "+00:00")).timestamp()


@contextmanager
def process_lock(data_dir: Path) -> Iterator[None]:
    """OS locks release on exit/crash, including Windows. No PID guessing."""
    data_dir.mkdir(parents=True, exist_ok=True)
    with (data_dir / "tracker.lock").open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Another tracker process is already using this DATA_DIR") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class State:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "tracker.sqlite3"
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sources (
                source_key TEXT PRIMARY KEY,
                initialized INTEGER NOT NULL DEFAULT 0,
                cursor TEXT,
                metadata TEXT NOT NULL DEFAULT '{}',
                baseline_at REAL,
                last_success_at REAL,
                last_error TEXT
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                channel_id TEXT NOT NULL,
                post_key TEXT NOT NULL,
                post_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('baseline', 'pending', 'sent')),
                translation_json TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                retry_at REAL NOT NULL DEFAULT 0,
                last_error TEXT,
                message_id TEXT,
                queued_at REAL NOT NULL,
                sent_at REAL,
                PRIMARY KEY(channel_id, post_key)
            );
            CREATE INDEX IF NOT EXISTS pending_delivery ON deliveries(channel_id, status, retry_at);
            CREATE TABLE IF NOT EXISTS observed_posts (
                source_key TEXT NOT NULL,
                post_id TEXT NOT NULL,
                post_json TEXT NOT NULL,
                posted_at REAL NOT NULL,
                PRIMARY KEY(source_key, post_id)
            );
            CREATE TABLE IF NOT EXISTS delivery_limits (
                channel_id TEXT PRIMARY KEY,
                not_before REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runtime (
                id INTEGER PRIMARY KEY CHECK(id=1),
                heartbeat REAL NOT NULL,
                details TEXT NOT NULL
            );
        """)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def source(self, source_key: str) -> SourceStateRecord:
        row = self.db.execute("SELECT * FROM sources WHERE source_key=?", (source_key,)).fetchone()
        if row is None:
            return {"initialized": False, "cursor": None, "metadata": {}, "baseline_at": None}
        return cast(SourceStateRecord, {**dict(row), "metadata": json.loads(row["metadata"])})

    def contextual_posts(self, source_key: str, posts: list[Post], now: float) -> list[Post]:
        """Cache source observations inside the caller's ingestion transaction."""
        for post in posts:
            raw_post = replace(post, reset_context_id="", reset_context_type="")
            self.db.execute(
                """
                INSERT INTO observed_posts VALUES (?, ?, ?, ?)
                ON CONFLICT(source_key, post_id) DO UPDATE SET
                    post_json=excluded.post_json, posted_at=excluded.posted_at
                """,
                (
                    source_key,
                    post.id,
                    json.dumps(asdict(raw_post), ensure_ascii=False),
                    post_epoch(post),
                ),
            )
        self.db.execute(
            "DELETE FROM observed_posts WHERE source_key=? AND posted_at<?",
            (source_key, now - CONTEXT_MAX_AGE),
        )
        self.db.execute(
            """
            DELETE FROM observed_posts WHERE source_key=? AND post_id NOT IN (
                SELECT post_id FROM observed_posts WHERE source_key=?
                ORDER BY posted_at DESC, post_id DESC LIMIT ?
            )
            """,
            (source_key, source_key, CONTEXT_MAX_POSTS),
        )
        observed = {
            row["post_id"]: Post(**json.loads(row["post_json"]))
            for row in self.db.execute(
                "SELECT post_id, post_json FROM observed_posts WHERE source_key=?", (source_key,)
            )
        }
        candidates = {post.id: post for post in posts}
        pending_posts: dict[str, Post] = {}
        for row in self.db.execute(
            "SELECT post_key, post_json FROM deliveries WHERE status='pending'"
        ):
            queued = Post(**json.loads(row["post_json"]))
            previous = pending_posts.get(row["post_key"])
            if previous is None or int(queued.id) > int(previous.id):
                pending_posts[row["post_key"]] = queued
        for post in posts:
            root = observed.get(post.reply_to_id)
            if root is not None and root.key in pending_posts:
                # A cursor-based source may return the explanation without the
                # original. Refresh only an already queued report; do not turn
                # old observations or sent messages into new deliveries.
                queued = pending_posts[root.key]
                if (
                    queued.username.casefold() == root.username.casefold()
                    and queued.source == root.source
                ):
                    candidates.setdefault(queued.id, observed.get(queued.id, queued))
        return [bind_reset_context(post, observed) for post in candidates.values()]

    def withdraw_pending_edit(self, channel_id: str, post: Post) -> None:
        """A filtered newer edit must not leave its obsolete report deliverable."""
        existing = self.db.execute(
            "SELECT post_json FROM deliveries WHERE channel_id=? AND post_key=? AND status='pending'",
            (channel_id, post.key),
        ).fetchone()
        if existing is None or int(post.id) <= int(Post(**json.loads(existing["post_json"])).id):
            return
        # Keep the canonical key observed, as with an initial baseline, so an
        # old version reappearing in a feed cannot resurrect the withdrawn alert.
        self.db.execute(
            """
            UPDATE deliveries SET status='baseline', post_json=?, translation_json=NULL,
                attempts=0, retry_at=0, last_error=NULL
            WHERE channel_id=? AND post_key=? AND status='pending'
            """,
            (json.dumps(asdict(post), ensure_ascii=False), channel_id, post.key),
        )

    def refresh_pending_post(self, channel_id: str, post: Post, raw: str) -> None:
        """Refresh an edit or newly resolved context without replaying sent rows."""
        existing = self.db.execute(
            "SELECT post_json, status FROM deliveries WHERE channel_id=? AND post_key=?",
            (channel_id, post.key),
        ).fetchone()
        if existing is None or existing["status"] != "pending":
            return
        previous = Post(**json.loads(existing["post_json"]))
        edited = int(post.id) > int(previous.id)
        context_changed = post.id == previous.id and (
            post.reset_context_id,
            post.reset_context_type,
        ) != (previous.reset_context_id, previous.reset_context_type)
        if not edited and not context_changed:
            return
        # A context-only improvement does not require translating the same body
        # again. A changed source body or edit invalidates the old translation.
        clear_translation = edited or post.text != previous.text
        self.db.execute(
            """
            UPDATE deliveries SET post_json=?,
                translation_json=CASE WHEN ? THEN NULL ELSE translation_json END
            WHERE channel_id=? AND post_key=? AND status='pending'
            """,
            (raw, clear_translation, channel_id, post.key),
        )

    def ingest(
        self,
        source_key: str,
        channel_id: str,
        batch: Batch,
        keywords: tuple[str, ...],
        *,
        now: float | None = None,
    ) -> int:
        now = time.time() if now is None else now
        queued = 0
        with self.db:
            source = self.source(source_key)
            initial = not source["initialized"]
            baseline = now if initial else cast(float, source["baseline_at"])
            for post in self.contextual_posts(source_key, batch.posts, now):
                if not matches_post(post, keywords):
                    self.withdraw_pending_edit(channel_id, post)
                    continue
                # A curated feed can introduce an old item later. Do not turn
                # that into a false "new post" alert following a cold start.
                status = "baseline" if initial or post_epoch(post) <= baseline else "pending"
                inserted = self.db.execute(
                    """
                    INSERT OR IGNORE INTO deliveries
                        (channel_id, post_key, post_json, status, queued_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        channel_id,
                        post.key,
                        json.dumps(asdict(post), ensure_ascii=False),
                        status,
                        now,
                    ),
                )
                queued += int(inserted.rowcount == 1 and status == "pending")
                if inserted.rowcount == 0 and status == "pending":
                    self.refresh_pending_post(
                        channel_id, post, json.dumps(asdict(post), ensure_ascii=False)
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
        return queued

    def source_failed(self, source_key: str, message: str) -> None:
        with self.db:
            self.db.execute(
                """
                INSERT INTO sources (source_key, last_error) VALUES (?, ?)
                ON CONFLICT(source_key) DO UPDATE SET last_error=excluded.last_error
                """,
                (source_key, message[:300]),
            )

    def pending(
        self, channel_id: str, *, now: float | None = None, limit: int = 10
    ) -> list[PendingDeliveryRecord]:
        now = time.time() if now is None else now
        gate = self.db.execute(
            "SELECT not_before FROM delivery_limits WHERE channel_id=?", (channel_id,)
        ).fetchone()
        if gate is not None and gate["not_before"] > now:
            return []
        rows = self.db.execute(
            """
            SELECT * FROM deliveries
            WHERE channel_id=? AND status='pending' AND retry_at<=?
            ORDER BY queued_at, rowid LIMIT ?
            """,
            (channel_id, now, limit),
        ).fetchall()
        results: list[PendingDeliveryRecord] = []
        for row in rows:
            item = dict(row)
            item["post"] = Post(**json.loads(item.pop("post_json")))
            translated = item.pop("translation_json")
            item["translation"] = Translation(**json.loads(translated)) if translated else None
            results.append(cast(PendingDeliveryRecord, item))
        return results

    def cache_translation(self, channel_id: str, post_key: str, value: Translation) -> None:
        with self.db:
            self.db.execute(
                """
                UPDATE deliveries SET translation_json=?
                WHERE channel_id=? AND post_key=? AND status='pending'
                """,
                (json.dumps(asdict(value), ensure_ascii=False), channel_id, post_key),
            )

    def sent(
        self, channel_id: str, post_key: str, message_id: str, *, now: float | None = None
    ) -> None:
        with self.db:
            self.db.execute(
                """
                UPDATE deliveries SET status='sent', message_id=?, sent_at=?, last_error=NULL
                WHERE channel_id=? AND post_key=? AND status='pending'
                """,
                (message_id, time.time() if now is None else now, channel_id, post_key),
            )

    def delivery_failed(
        self,
        channel_id: str,
        post_key: str,
        message: str,
        delay: float,
        *,
        now: float | None = None,
    ) -> None:
        now = time.time() if now is None else now
        with self.db:
            self.db.execute(
                """
                UPDATE deliveries SET attempts=attempts+1, retry_at=?, last_error=?
                WHERE channel_id=? AND post_key=? AND status='pending'
                """,
                (now + delay, message[:300], channel_id, post_key),
            )
            self.db.execute(
                """
                INSERT INTO delivery_limits (channel_id, not_before) VALUES (?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    not_before=MAX(delivery_limits.not_before, excluded.not_before)
                """,
                (channel_id, now + delay),
            )

    def next_delivery(self, channel_id: str) -> float | None:
        due = self.db.execute(
            "SELECT MIN(retry_at) AS due FROM deliveries WHERE channel_id=? AND status='pending'",
            (channel_id,),
        ).fetchone()["due"]
        gate = self.db.execute(
            "SELECT not_before FROM delivery_limits WHERE channel_id=?", (channel_id,)
        ).fetchone()
        return max(due, gate["not_before"]) if due is not None and gate is not None else due

    def heartbeat(self, details: dict[str, object], *, now: float | None = None) -> None:
        with self.db:
            self.db.execute(
                """
                INSERT INTO runtime VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    heartbeat=excluded.heartbeat,
                    details=excluded.details
                """,
                (time.time() if now is None else now, json.dumps(details, ensure_ascii=False)),
            )


def read_status(
    data_dir: Path, poll_seconds: int = 60, *, now: float | None = None
) -> dict[str, Any]:
    now = time.time() if now is None else now
    path = data_dir / "tracker.sqlite3"
    if not path.is_file():
        return {"running": False, "message": "No state yet. Configure .env and start the tracker."}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        runtime = db.execute("SELECT * FROM runtime WHERE id=1").fetchone()
        if runtime is None:
            return {"running": False, "message": "No tracker heartbeat recorded."}
        details = json.loads(runtime["details"])
        age = max(0, now - runtime["heartbeat"])
        result = {
            "running": not details.get("stopped", False) and age < max(300, poll_seconds * 3),
            "heartbeat_age_seconds": round(age, 1),
            **details,
        }
        if "destinations" in details:
            where, params = "channel_id IN (SELECT channel_id FROM routes)", ()
        else:
            where, params = "channel_id=?", (details.get("channel_id", ""),)
        result["deliveries"] = {
            row["status"]: row["total"]
            for row in db.execute(
                f"SELECT status,COUNT(*) total FROM deliveries WHERE {where} GROUP BY status",
                params,
            )
        }
        row = db.execute(
            "SELECT initialized, last_success_at, last_error FROM sources WHERE source_key=?",
            (details.get("source_key", ""),),
        ).fetchone()
        if row:
            result["source_health"] = dict(row)
        pending = db.execute(
            f"""
            SELECT last_error FROM deliveries
            WHERE {where} AND status='pending' AND last_error IS NOT NULL
            ORDER BY queued_at DESC LIMIT 1
            """,
            params,
        ).fetchone()
        if pending:
            result["last_delivery_error"] = pending["last_error"]
        return result
