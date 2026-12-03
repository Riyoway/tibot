"""Read-only X and explicitly limited community-feed adapters.

Neither adapter commits a cursor. A batch is returned only after its entire
response has been validated, so callers can persist posts and the cursor in
one transaction.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlsplit

from .config import Config
from .http import HttpClient, HttpError
from .models import Batch, Post

X_BASE = "https://api.x.com/2"
TRACKER_URL = "https://codex-reset.com/api/feed"
MAX_TIMELINE_PAGES = 40
_ID = re.compile(r"^[0-9]{1,20}$")


class SourceError(RuntimeError):
    """An incomplete or invalid source response; retry without advancing."""


def _id(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise SourceError(f"Source returned an invalid {label}.")
    return value


def _timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise SourceError(f"Source returned an invalid {label}.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("A timezone is required")
        return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    except (ValueError, OverflowError):
        raise SourceError(f"Source returned an invalid {label}.") from None


def _document(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise SourceError("Source returned a non-object response.")
    if payload.get("errors") not in (None, []):
        raise SourceError("Source returned partial data or an API error; cursor unchanged.")
    return payload


def _newest(ids: list[str], cursor: str | None) -> str | None:
    candidates = ids + ([cursor] if cursor else [])
    return max(candidates, key=int) if candidates else None


def _chronological(posts: list[Post]) -> list[Post]:
    return sorted(
        posts,
        key=lambda p: (datetime.fromisoformat(p.created_at.replace("Z", "+00:00")), int(p.id)),
    )


def _reference_id(references: list[dict[str, Any]], kind: str) -> str:
    ids = {
        _id(ref.get("id"), "referenced post ID") for ref in references if ref.get("type") == kind
    }
    if len(ids) > 1:
        raise SourceError("X returned ambiguous post references.")
    return next(iter(ids), "")


class XSource:
    """Monitor the author's timeline, including replies and quote commentary."""

    name = "x"

    def __init__(self, config: Config, client: HttpClient) -> None:
        self.config = config
        self.client = client

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.config.x_bearer_token}",
            "User-Agent": self.config.user_agent,
            "Accept": "application/json",
        }

    def _user_id(self, metadata: dict[str, str]) -> str:
        explicit = getattr(self.config, "x_user_id", "")
        if explicit:
            return _id(explicit, "configured user ID")
        cached = metadata.get("x_user_id")
        if cached and metadata.get("x_username", "").casefold() == self.config.username.casefold():
            return _id(cached, "cached user ID")
        response = _document(
            self.client.request_json(
                "GET", f"{X_BASE}/users/by/username/{self.config.username}", headers=self._headers()
            )
        )
        user = response.get("data")
        if not isinstance(user, dict):
            raise SourceError("X user lookup returned no user.")
        if (
            not isinstance(user.get("username"), str)
            or user["username"].casefold() != self.config.username.casefold()
        ):
            raise SourceError("X user lookup returned a different account.")
        return _id(user.get("id"), "X user ID")

    def _page(self, user_id: str, params: dict[str, str], style: str) -> dict[str, Any]:
        query = dict(params)
        if style == "post":
            # Generated current API schemas use these names. The integration
            # guide still uses legacy names, supported by the fallback below.
            query["post.fields"] = "created_at,lang,note_post"
            query["expansions"] = "author_id,referenced_posts,edit_history_post_ids"
        else:
            query["tweet.fields"] = (
                "author_id,created_at,lang,note_tweet,referenced_tweets,edit_history_tweet_ids"
            )
        return _document(
            self.client.request_json(
                "GET",
                f"{X_BASE}/users/{user_id}/tweets?{urlencode(query)}",
                headers=self._headers(),
            )
        )

    def _post(self, item: Any, user_id: str) -> Post | None:
        if not isinstance(item, dict):
            raise SourceError("X returned a malformed post.")
        post_id = _id(item.get("id"), "post ID")
        references = item.get("referenced_posts", item.get("referenced_tweets", []))
        if not isinstance(references, list) or any(not isinstance(ref, dict) for ref in references):
            raise SourceError("X returned malformed post references.")
        if any(ref.get("type") == "retweeted" for ref in references):
            return None
        author = item.get("author_id")
        if author is not None and _id(author, "post author ID") != user_id:
            raise SourceError("X timeline returned a post from a different author.")
        text = item.get("text")
        for field in ("note_post", "note_tweet"):
            note = item.get(field)
            if note is not None:
                if (
                    not isinstance(note, dict)
                    or not isinstance(note.get("text"), str)
                    or not note["text"].strip()
                ):
                    raise SourceError("X returned malformed long-form text.")
                text = note["text"]
                break
        if not isinstance(text, str) or not text.strip():
            raise SourceError("X returned a post without text.")
        history = item.get("edit_history_post_ids", item.get("edit_history_tweet_ids", [post_id]))
        if not isinstance(history, list) or not history:
            raise SourceError("X returned malformed post edit history.")
        for entry in history:
            _id(entry, "post edit ID")
        if post_id not in history:
            raise SourceError("X post is missing from its own edit history.")
        return Post(
            id=post_id,
            text=text,
            created_at=_timestamp(item.get("created_at"), "post timestamp"),
            username=self.config.username,
            canonical_id=history[0],
            is_reply=any(ref.get("type") == "replied_to" for ref in references)
            or bool(item.get("in_reply_to_user_id")),
            source=self.name,
            reply_to_id=_reference_id(references, "replied_to"),
            quoted_post_id=_reference_id(references, "quoted"),
        )

    def fetch(
        self, cursor: str | None, metadata: dict[str, str], *, initial: bool = False
    ) -> Batch:
        observed_at = datetime.now(UTC)
        if cursor is not None:
            _id(cursor, "cursor")
        user_id = self._user_id(metadata)
        state = dict(metadata)
        configured_style = getattr(self.config, "x_field_style", "post")
        if configured_style not in ("post", "tweet"):
            raise SourceError("X field style must be post or tweet.")
        style = configured_style
        if (
            configured_style == "post"
            and state.get("x_username", "").casefold() == self.config.username.casefold()
        ):
            style = state.get("x_field_style", configured_style)
            if style not in ("post", "tweet"):
                style = configured_style
        params = {"max_results": "5" if initial else "100", "exclude": "retweets"}
        if cursor is not None:
            params["since_id"] = cursor
        elif (
            not initial
            and state.get("x_username", "").casefold() == self.config.username.casefold()
            and state.get("x_bootstrap_start_time")
        ):
            params["start_time"] = _timestamp(
                state["x_bootstrap_start_time"], "bootstrap timestamp"
            )
        posts: dict[str, Post] = {}
        ids: list[str] = []
        seen_tokens: set[str] = set()
        for page_number in range(MAX_TIMELINE_PAGES):
            try:
                response = self._page(user_id, params, style)
            except HttpError as exc:
                if page_number != 0 or style != "post" or exc.status != 400:
                    raise
                # GET-only compatibility attempt. A second error is surfaced.
                style = "tweet"
                response = self._page(user_id, params, style)
            page_meta = response.get("meta")
            if not isinstance(page_meta, dict):
                raise SourceError("X returned a response without pagination metadata.")
            data = response.get("data", [])
            if not isinstance(data, list):
                raise SourceError("X returned an invalid posts list.")
            count = page_meta.get("result_count")
            if not isinstance(count, int) or isinstance(count, bool) or count != len(data):
                raise SourceError("X returned an inconsistent result count.")
            for item in data:
                post = self._post(item, user_id)
                ids.append(_id(item.get("id"), "post ID"))
                if post is not None:
                    posts[post.id] = post
            next_token = page_meta.get("next_token")
            if next_token is not None and (not isinstance(next_token, str) or not next_token):
                raise SourceError("X returned an invalid pagination token.")
            if initial or next_token is None:
                state.update(
                    x_user_id=user_id, x_username=self.config.username, x_field_style=style
                )
                newest = _newest(ids, cursor)
                if newest is not None:
                    state.pop("x_bootstrap_start_time", None)
                elif initial:
                    # A fresh, legitimately empty timeline has no ID cursor.
                    # Bound later polls to startup instead of fetching history
                    # if X subsequently exposes older posts. The engine owns
                    # the exact startup boundary; this one-second overlap is
                    # only a retrieval bound and is safe to deduplicate.
                    state["x_bootstrap_start_time"] = (observed_at - timedelta(seconds=1)).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                return Batch(_chronological(list(posts.values())), newest, state)
            if next_token in seen_tokens:
                raise SourceError("X repeated a pagination token; cursor unchanged.")
            seen_tokens.add(next_token)
            params["pagination_token"] = next_token
        raise SourceError("X pagination exceeded its safety limit; cursor unchanged.")


class TrackerSource:
    """Optional curated announcement feed, not a complete account timeline."""

    name = "tracker"

    def __init__(self, config: Config, client: HttpClient) -> None:
        self.config = config
        self.client = client

    def fetch(
        self, cursor: str | None, metadata: dict[str, str], *, initial: bool = False
    ) -> Batch:
        if self.config.username.casefold() != "thsottiaux":
            raise SourceError("The community tracker only supports @thsottiaux.")
        if cursor is not None:
            _id(cursor, "cursor")
        response = _document(
            self.client.request_json(
                "GET",
                TRACKER_URL,
                headers={"User-Agent": self.config.user_agent, "Accept": "application/json"},
            )
        )
        if response.get("stale") is not False:
            raise SourceError("The community tracker is stale or its freshness is unknown.")
        fetched_at = _timestamp(response.get("fetched_at"), "tracker fetch timestamp")
        newest_post_at = _timestamp(response.get("newest_post_at"), "tracker newest-post timestamp")
        profile = response.get("profile")
        if profile is not None and (
            not isinstance(profile, dict)
            or str(profile.get("handle", "")).casefold() != "thsottiaux"
        ):
            raise SourceError("The community tracker returned a different account.")
        data = response.get("tweets")
        if not isinstance(data, list) or not data:
            raise SourceError(
                "The community tracker returned an unexpectedly empty announcement feed."
            )
        posts: dict[str, Post] = {}
        for item in data:
            if not isinstance(item, dict):
                raise SourceError("The community tracker returned a malformed post.")
            post_id = _id(item.get("id"), "tracker post ID")
            text = item.get("text")
            if not isinstance(text, str) or not text.strip():
                raise SourceError("The community tracker returned a post without text.")
            url = item.get("url")
            if not isinstance(url, str):
                raise SourceError("The community tracker returned no original X URL.")
            try:
                parsed_url = urlsplit(url)
                valid_url = (
                    parsed_url.scheme == "https"
                    and parsed_url.hostname
                    in ("x.com", "www.x.com", "twitter.com", "www.twitter.com")
                    and not parsed_url.username
                    and not parsed_url.password
                    and parsed_url.port in (None, 443)
                    and parsed_url.path.rstrip("/").casefold() == f"/thsottiaux/status/{post_id}"
                )
            except ValueError:
                valid_url = False
            if not valid_url:
                raise SourceError("The community tracker returned a mismatched original X URL.")
            reply = item.get("is_reply", False)
            if not isinstance(reply, bool):
                raise SourceError("The community tracker returned a malformed reply flag.")
            posts[post_id] = Post(
                id=post_id,
                text=text,
                created_at=_timestamp(item.get("at"), "tracker post timestamp"),
                username="thsottiaux",
                canonical_id=post_id,
                is_reply=reply,
                source=self.name,
                reply_to_id=(
                    _id(item["in_reply_to_tweet_id"], "tracker parent post ID")
                    if item.get("in_reply_to_tweet_id") is not None
                    else ""
                ),
            )
        state = dict(metadata)
        state.update(
            tracker_fetched_at=fetched_at,
            tracker_newest_post_at=newest_post_at,
            tracker_scope="announcement_feed",
        )
        # Do not filter by since_id: the curator may ingest an older post later.
        return Batch(_chronological(list(posts.values())), _newest(list(posts), cursor), state)
