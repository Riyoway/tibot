"""HTTP boundary regressions: backoff, malformed input, and secret redaction."""

import json
import traceback
import unittest
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import format_datetime
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Thread
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, build_opener

from tibot.http import HttpClient, HttpError, _NoRedirect, retry_delay

SECRET = "fictional-credential-should-never-be-logged"
URL = f"https://api.example.test/posts?secret={SECRET}"


def headers(**values):
    message = Message()
    for key, value in values.items():
        message[key] = str(value)
    return message


class Response(BytesIO):
    def __init__(self, content=b"{}", response_headers=None):
        super().__init__(content)
        self.headers = response_headers or headers()


class TruncatedResponse(Response):
    def read(self, _size=-1):
        raise IncompleteRead(SECRET.encode(), 100)


class RetryDelayTests(unittest.TestCase):
    def test_fractional_body_delay_is_preserved(self):
        self.assertAlmostEqual(
            retry_delay(headers(**{"Retry-After": "0.125"}), {"retry_after": 0.375}), 0.375
        )

    def test_longest_header_body_and_absolute_delay_wins(self):
        response_headers = headers(
            **{
                "Retry-After": "3.5",
                "X-RateLimit-Reset-After": "6.25",
                "X-Rate-Limit-Reset": "1008.75",
            }
        )
        with patch("tibot.http.time.time", return_value=1000):
            self.assertAlmostEqual(retry_delay(response_headers, {"retry_after": 4.125}), 8.75)

    def test_both_absolute_reset_spellings_use_epoch_seconds(self):
        with patch("tibot.http.time.time", return_value=1000):
            self.assertEqual(retry_delay(headers(**{"X-RateLimit-Reset": "1010"})), 10)
            self.assertEqual(retry_delay(headers(**{"X-Rate-Limit-Reset": "999"})), 0)

    def test_http_date_retry_after_uses_utc(self):
        now = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)

        class FixedDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz else now.replace(tzinfo=None)

        response_headers = headers(
            **{"Retry-After": format_datetime(now + timedelta(seconds=17), usegmt=True)}
        )
        with patch("tibot.http.datetime", FixedDateTime):
            self.assertEqual(retry_delay(response_headers), 17)

    def test_invalid_nonfinite_or_negative_delays_are_ignored(self):
        for value in ("NaN", "Infinity", "-1", "not a date", None):
            with self.subTest(value=value):
                self.assertIsNone(
                    retry_delay(headers(**{"Retry-After": value}), {"retry_after": value})
                )


class HttpClientTests(unittest.TestCase):
    def client(self, *responses, max_bytes=4096):
        client = HttpClient("tibot/test (+https://riyo.me)", max_bytes=max_bytes)
        client.opener = Mock()
        client.opener.open.side_effect = list(responses)
        return client

    def assert_redacted(self, exc):
        rendered = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.assertNotIn(SECRET, str(exc))
        self.assertNotIn(SECRET, repr(exc))
        self.assertNotIn(SECRET, rendered)
        self.assertEqual(exc.service, "api.example.test")

    def test_discord_delete_204_is_success(self):
        response = Response(b"")
        response.status = 204
        client = self.client(response)
        self.assertEqual(client.request_json("DELETE", URL), {})

    def test_429_suppresses_requests_until_its_cooldown_expires(self):
        failure = HTTPError(
            URL, 429, SECRET, headers(**{"Retry-After": "3"}), BytesIO(b'{"retry_after":2.5}')
        )
        client = self.client(failure, Response())
        with patch("tibot.http.time.monotonic", return_value=100):
            with self.assertRaises(HttpError) as first:
                client.request_json("GET", URL)
        self.assertEqual(first.exception.retry_after, 3)
        with patch("tibot.http.time.monotonic", return_value=101):
            with self.assertRaises(HttpError) as second:
                client.request_json("GET", URL)
        self.assertEqual(second.exception.status, 429)
        self.assertEqual(second.exception.retry_after, 2)
        self.assertEqual(client.opener.open.call_count, 1)
        with patch("tibot.http.time.monotonic", return_value=104):
            self.assertEqual(client.request_json("GET", URL), {})
        self.assertEqual(client.opener.open.call_count, 2)

    def test_zero_remaining_success_establishes_cooldown_without_losing_response(self):
        response = Response(
            b'{"ok":true}',
            headers(**{"X-RateLimit-Remaining": "0", "X-RateLimit-Reset-After": "2.5"}),
        )
        client = self.client(response)
        with patch("tibot.http.time.monotonic", return_value=50):
            self.assertEqual(client.request_json("GET", URL), {"ok": True})
        with patch("tibot.http.time.monotonic", return_value=51):
            with self.assertRaises(HttpError) as caught:
                client.request_json("GET", URL)
        self.assertEqual(caught.exception.retry_after, 1.5)
        self.assertEqual(client.opener.open.call_count, 1)

    def test_other_origins_are_not_blocked_by_a_cooldown(self):
        client = self.client(Response())
        client.cooldowns["https://api.example.test"] = 100
        with patch("tibot.http.time.monotonic", return_value=50):
            self.assertEqual(client.request_json("GET", "https://other.example.test/"), {})

    def test_http_error_never_includes_error_body_url_or_authorization(self):
        body = BytesIO(json.dumps({"message": SECRET}).encode())
        failure = HTTPError(URL, 401, SECRET, headers(), body)
        client = self.client(failure)
        with self.assertRaises(HttpError) as caught:
            client.request_json("GET", URL, headers={"Authorization": f"Bearer {SECRET}"})
        self.assertEqual(caught.exception.status, 401)
        self.assert_redacted(caught.exception)
        self.assertTrue(body.closed)

    def test_network_errors_and_invalid_json_are_redacted(self):
        failures = [
            URLError(f"failed to fetch {URL}"),
            TimeoutError(SECRET),
            ConnectionError(SECRET),
            Response(f"invalid {SECRET}".encode()),
            Response(b"\xff"),
        ]
        for failure in failures:
            with self.subTest(kind=type(failure).__name__):
                client = self.client(failure)
                with self.assertRaises(HttpError) as caught:
                    client.request_json("GET", URL)
                self.assert_redacted(caught.exception)

    def test_arrays_scalars_and_oversized_json_are_rejected(self):
        for raw in (b"[]", b"null", b"123", b'{"message":"' + SECRET.encode() + b'"}'):
            with self.subTest(raw_size=len(raw)):
                client = self.client(Response(raw), max_bytes=16)
                with self.assertRaises(HttpError) as caught:
                    client.request_json("GET", URL)
                self.assert_redacted(caught.exception)

    def test_truncated_success_response_is_a_redacted_http_failure(self):
        client = self.client(TruncatedResponse())
        with self.assertRaises(HttpError) as caught:
            client.request_json("GET", URL)
        self.assert_redacted(caught.exception)

    def test_truncated_error_body_preserves_status_and_header_backoff(self):
        failure = HTTPError(
            URL, 429, SECRET, headers(**{"Retry-After": "2.5"}), TruncatedResponse()
        )
        client = self.client(failure)
        with self.assertRaises(HttpError) as caught:
            client.request_json("GET", URL)
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(caught.exception.retry_after, 2.5)
        self.assert_redacted(caught.exception)

    def test_utf8_json_request_is_sent_without_ascii_corruption(self):
        client = self.client(Response(b'\xef\xbb\xbf{"ok":true}'))
        result = client.request_json(
            "POST",
            URL,
            headers={"Authorization": f"Bearer {SECRET}"},
            json_body={"text": "リセット"},
        )
        request = client.opener.open.call_args.args[0]
        self.assertEqual(json.loads(request.data.decode("utf-8")), {"text": "リセット"})
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(result, {"ok": True})


class RedirectIntegrationTests(unittest.TestCase):
    def test_cross_origin_redirect_never_receives_the_authorization_header(self):
        received_at_source = []
        received_at_target = []

        class TargetHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                received_at_target.append(self.headers.get("Authorization"))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        target = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)

        class SourceHandler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                received_at_source.append(self.headers.get("Authorization"))
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{target.server_port}/target")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        source = ThreadingHTTPServer(("127.0.0.1", 0), SourceHandler)
        threads = [
            Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            for server in (source, target)
        ]
        for thread in threads:
            thread.start()
        try:
            client = HttpClient("tibot/test")
            # No environment proxy may intercept this loopback-only fixture.
            client.opener = build_opener(ProxyHandler({}), _NoRedirect())
            with self.assertRaises(HttpError) as caught:
                client.request_json(
                    "GET",
                    f"http://127.0.0.1:{source.server_port}/source",
                    headers={"Authorization": f"Bearer {SECRET}"},
                )
            self.assertEqual(caught.exception.status, 302)
            self.assertEqual(received_at_source, [f"Bearer {SECRET}"])
            self.assertEqual(received_at_target, [])
        finally:
            for server in (source, target):
                server.shutdown()
                server.server_close()
            for thread in threads:
                thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
