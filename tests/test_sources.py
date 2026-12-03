"""Provider fixtures cover lost-post, wrong-author and incomplete-feed risks."""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tibot.http import HttpError
from tibot.sources import SourceError, TrackerSource, XSource


def config(**changes):
    values = dict(
        username="thsottiaux",
        x_bearer_token="fake-token",
        x_user_id="123",
        x_field_style="post",
        user_agent="tibot/1.0 (+https://riyo.me)",
    )
    values.update(changes)
    return SimpleNamespace(**values)


def post(post_id, text="A reset", **changes):
    value = dict(id=post_id, text=text, author_id="123", created_at="2026-12-02T01:00:00Z")
    value.update(changes)
    return value


def page(posts, **metadata):
    return {"data": posts, "meta": {"result_count": len(posts), **metadata}}


class FakeClient:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def request_json(self, method, url, headers=None, json_body=None):
        self.requests.append((method, url, headers, json_body))
        if not self.responses:
            raise AssertionError("Unexpected HTTP request")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return deepcopy(response)


def tracker_payload(*items, **changes):
    payload = dict(
        stale=False,
        fetched_at="2026-12-02T03:00:00Z",
        newest_post_at="2026-12-02T02:00:00Z",
        profile={"handle": "thsottiaux"},
        tweets=list(items),
    )
    payload.update(changes)
    return payload


def tracker_post(post_id, **changes):
    item = dict(
        id=post_id,
        text="A reset tomorrow",
        url=f"https://x.com/thsottiaux/status/{post_id}",
        at="2026-12-02T01:00:00Z",
        is_reply=False,
    )
    item.update(changes)
    return item


class XSourceTests(unittest.TestCase):
    def test_explicit_references_are_retained_without_quoted_text_merging(self):
        client = FakeClient(
            page(
                [
                    post(
                        "200",
                        "Done",
                        referenced_posts=[
                            {"type": "replied_to", "id": "100"},
                            {"type": "quoted", "id": "101"},
                        ],
                    )
                ]
            )
        )
        result = XSource(config(), client).fetch(None, {})
        self.assertEqual(result.posts[0].reply_to_id, "100")
        self.assertEqual(result.posts[0].quoted_post_id, "101")
        self.assertEqual(result.posts[0].text, "Done")
        query = parse_qs(urlsplit(client.requests[0][1]).query)
        self.assertIn("referenced_posts", query["expansions"][0])

    def test_ambiguous_or_invalid_reference_ids_do_not_advance(self):
        for references in (
            [{"type": "replied_to", "id": "not-an-id"}],
            [{"type": "quoted", "id": "100"}, {"type": "quoted", "id": "101"}],
        ):
            with self.subTest(references=references), self.assertRaises(SourceError):
                XSource(
                    config(), FakeClient(page([post("200", referenced_tweets=references)]))
                ).fetch(None, {})

    def test_pagination_collects_every_page_before_advancing_cursor(self):
        client = FakeClient(
            page([post("103")], next_token="next"), page([post("102"), post("101")])
        )
        result = XSource(config(), client).fetch("100", {})
        self.assertEqual([p.id for p in result.posts], ["101", "102", "103"])
        self.assertEqual(result.cursor, "103")
        queries = [parse_qs(urlsplit(req[1]).query) for req in client.requests]
        self.assertEqual(queries[0]["since_id"], ["100"])
        self.assertEqual(queries[1]["since_id"], ["100"])
        self.assertEqual(queries[1]["pagination_token"], ["next"])
        self.assertEqual(queries[0]["exclude"], ["retweets"])

    def test_initial_only_samples_five_and_does_not_follow_history(self):
        client = FakeClient(page([post("103"), post("101")], next_token="history"))
        result = XSource(config(), client).fetch(None, {}, initial=True)
        self.assertEqual(result.cursor, "103")
        self.assertEqual(len(client.requests), 1)
        self.assertEqual(parse_qs(urlsplit(client.requests[0][1]).query)["max_results"], ["5"])

    def test_partial_second_page_cannot_be_mistaken_for_success(self):
        client = FakeClient(
            page([post("103")], next_token="next"),
            {
                "data": [post("102")],
                "meta": {"result_count": 1},
                "errors": [{"title": "Unavailable"}],
            },
        )
        metadata = {"existing": "kept"}
        with self.assertRaises(SourceError):
            XSource(config(), client).fetch("100", metadata)
        self.assertEqual(metadata, {"existing": "kept"})

    def test_empty_response_preserves_the_cursor(self):
        client = FakeClient({"meta": {"result_count": 0}})
        result = XSource(config(), client).fetch("100", {})
        self.assertEqual(result.posts, [])
        self.assertEqual(result.cursor, "100")

    def test_empty_initial_timeline_records_a_time_bound_for_cursorless_poll(self):
        client = FakeClient({"meta": {"result_count": 0}}, page([post("101")]))
        source = XSource(config(), client)
        first = source.fetch(None, {}, initial=True)
        self.assertIsNone(first.cursor)
        self.assertIn("x_bootstrap_start_time", first.metadata)
        second = source.fetch(first.cursor, first.metadata)
        query = parse_qs(urlsplit(client.requests[1][1]).query)
        self.assertEqual(query["start_time"], [first.metadata["x_bootstrap_start_time"]])
        self.assertNotIn("since_id", query)
        self.assertNotIn("x_bootstrap_start_time", second.metadata)

    def test_invalid_post_field_falls_back_once_and_caches_legacy_dialect(self):
        client = FakeClient(HttpError(400, "api.x.com"), page([post("101")]), page([post("102")]))
        source = XSource(config(), client)
        first = source.fetch(None, {})
        source.fetch(first.cursor, first.metadata)
        queries = [parse_qs(urlsplit(req[1]).query) for req in client.requests]
        self.assertIn("post.fields", queries[0])
        self.assertIn("tweet.fields", queries[1])
        self.assertIn("tweet.fields", queries[2])
        self.assertEqual(first.metadata["x_field_style"], "tweet")
        self.assertEqual(client.requests[0][2]["Authorization"], "Bearer fake-token")

    def test_authentication_and_rate_limit_errors_are_not_field_fallbacks(self):
        for code in (401, 403, 429, 503):
            client = FakeClient(HttpError(code, "api.x.com"))
            with self.subTest(code=code), self.assertRaises(HttpError):
                XSource(config(), client).fetch(None, {})
            self.assertEqual(len(client.requests), 1)

    def test_failed_legacy_fallback_surfaces_error(self):
        client = FakeClient(HttpError(400, "api.x.com"), HttpError(400, "api.x.com"))
        with self.assertRaises(HttpError):
            XSource(config(), client).fetch(None, {})
        self.assertEqual(len(client.requests), 2)

    def test_long_form_and_reply_use_both_documented_dialects(self):
        cases = [
            ("note_post", "referenced_posts", "edit_history_post_ids"),
            ("note_tweet", "referenced_tweets", "edit_history_tweet_ids"),
        ]
        for note_key, refs_key, history_key in cases:
            with self.subTest(dialect=note_key):
                item = post(
                    "102",
                    "truncated",
                    **{
                        note_key: {"text": "Here is the whole reset announcement"},
                        refs_key: [{"type": "replied_to", "id": "99"}],
                        history_key: ["101", "102"],
                    },
                )
                result = XSource(config(), FakeClient(page([item]))).fetch("100", {})
                self.assertEqual(result.posts[0].text, "Here is the whole reset announcement")
                self.assertTrue(result.posts[0].is_reply)
                self.assertEqual(result.posts[0].key, "101")

    def test_quote_commentary_does_not_absorb_other_authors_reset_text(self):
        response = page(
            [post("101", "Look at this", referenced_posts=[{"type": "quoted", "id": "99"}])]
        )
        response["includes"] = {"posts": [post("99", "reset", author_id="456")]}
        result = XSource(config(), FakeClient(response)).fetch("100", {})
        self.assertEqual(result.posts[0].text, "Look at this")

    def test_wrong_author_is_rejected(self):
        with self.assertRaises(SourceError):
            XSource(config(), FakeClient(page([post("101", author_id="456")]))).fetch(None, {})

    def test_retweet_is_not_delivered_even_if_server_includes_it(self):
        response = page([post("101", referenced_tweets=[{"type": "retweeted", "id": "99"}])])
        result = XSource(config(), FakeClient(response)).fetch("100", {})
        self.assertEqual(result.posts, [])
        self.assertEqual(result.cursor, "101")

    def test_lookup_cached_and_bound_to_username(self):
        client = FakeClient(
            {"data": {"id": "123", "username": "thsottiaux"}},
            page([post("101")]),
            page([post("102")]),
        )
        source = XSource(config(x_user_id=""), client)
        first = source.fetch(None, {})
        second = source.fetch(first.cursor, first.metadata)
        self.assertEqual(second.cursor, "102")
        self.assertEqual(len([r for r in client.requests if "/by/username/" in r[1]]), 1)

    def test_mismatched_lookup_is_rejected(self):
        client = FakeClient({"data": {"id": "123", "username": "someoneelse"}})
        with self.assertRaises(SourceError):
            XSource(config(x_user_id=""), client).fetch(None, {})

    def test_repeated_pagination_token_raises_without_returning_partial_batch(self):
        client = FakeClient(
            page([post("103")], next_token="same"), page([post("102")], next_token="same")
        )
        with self.assertRaises(SourceError):
            XSource(config(), client).fetch("100", {})

    def test_page_limit_is_an_error_not_a_silent_truncation(self):
        client = FakeClient(
            page([post("103")], next_token="one"), page([post("102")], next_token="two")
        )
        with patch("tibot.sources.MAX_TIMELINE_PAGES", 2), self.assertRaises(SourceError):
            XSource(config(), client).fetch("100", {})

    def test_bad_date_or_result_count_is_not_acknowledged(self):
        for response in [
            page([post("101", created_at="2026-12-02")]),
            {"data": [post("101")], "meta": {"result_count": 0}},
        ]:
            with self.subTest(response=response), self.assertRaises(SourceError):
                XSource(config(), FakeClient(response)).fetch(None, {})


class TrackerSourceTests(unittest.TestCase):
    def test_parent_id_is_preserved_but_editorial_labels_do_not_change_text(self):
        item = tracker_post(
            "200",
            text="Done.",
            is_reply=True,
            in_reply_to_tweet_id="100",
            scope="global",
            kind="banked",
            explicit_reset_claim=True,
        )
        result = TrackerSource(config(), FakeClient(tracker_payload(item))).fetch(None, {})
        self.assertEqual(result.posts[0].reply_to_id, "100")
        self.assertEqual(result.posts[0].quoted_post_id, "")
        self.assertEqual(result.posts[0].text, "Done.")
        self.assertEqual(result.posts[0].reset_context_type, "")

    def test_invalid_parent_id_rejects_the_batch(self):
        item = tracker_post("200", in_reply_to_tweet_id="100?fake")
        with self.assertRaises(SourceError):
            TrackerSource(config(), FakeClient(tracker_payload(item))).fetch(None, {})

    def test_late_older_posts_are_returned_and_scope_is_explicit(self):
        client = FakeClient(
            tracker_payload(tracker_post("103"), tracker_post("101", is_reply=True))
        )
        result = TrackerSource(config(), client).fetch("102", {})
        self.assertEqual([p.id for p in result.posts], ["101", "103"])
        self.assertTrue(result.posts[0].is_reply)
        self.assertEqual(result.cursor, "103")
        self.assertEqual(result.metadata["tracker_scope"], "announcement_feed")
        self.assertTrue(all(p.source == "tracker" for p in result.posts))
        self.assertNotIn("Authorization", client.requests[0][2])

    def test_stale_or_unknown_freshness_is_rejected(self):
        for freshness in (True, None, "false"):
            with self.subTest(freshness=freshness), self.assertRaises(SourceError):
                TrackerSource(
                    config(), FakeClient(tracker_payload(tracker_post("101"), stale=freshness))
                ).fetch(None, {})

    def test_different_account_or_mismatched_link_is_rejected(self):
        bad_payloads = [
            tracker_payload(tracker_post("101"), profile={"handle": "someoneelse"}),
            tracker_payload(tracker_post("101", url="https://x.com/someoneelse/status/101")),
            tracker_payload(tracker_post("101", url="https://x.com/thsottiaux/status/999")),
            tracker_payload(tracker_post("101", url="https://evil.example/thsottiaux/status/101")),
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload), self.assertRaises(SourceError):
                TrackerSource(config(), FakeClient(payload)).fetch(None, {})

    def test_empty_or_malformed_feed_is_not_a_successful_initialization(self):
        for payload in [
            tracker_payload(),
            {},
            tracker_payload(tracker_post("101", text=None)),
            tracker_payload(tracker_post("101"), fetched_at="bad"),
        ]:
            with self.subTest(payload=payload), self.assertRaises(SourceError):
                TrackerSource(config(), FakeClient(payload)).fetch(None, {}, initial=True)

    def test_different_configured_account_fails_before_network(self):
        client = FakeClient()
        with self.assertRaises(SourceError):
            TrackerSource(config(username="other"), client).fetch(None, {})
        self.assertEqual(client.requests, [])


if __name__ == "__main__":
    unittest.main()
