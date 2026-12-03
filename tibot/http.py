"""Bounded HTTP calls, redacted failures, and conservative per-host cooldowns."""

import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from email.message import Message
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class HttpError(RuntimeError):
    def __init__(
        self, status: int | None, service: str = "HTTP service", retry_after: float | None = None
    ) -> None:
        self.status = status
        self.service = service
        self.retry_after = retry_after
        detail = f"HTTP {status}" if status else "network failure or invalid response"
        super().__init__(f"{service}: {detail}")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward API credentials to a redirected origin.
        return None


def _seconds(value: object) -> float | None:
    try:
        seconds = float(str(value))
        if 0 <= seconds < float("inf"):
            return seconds
    except (TypeError, ValueError):
        pass
    return None


def retry_delay(headers: Mapping[str, str] | Message, body: object = None) -> float | None:
    delays: list[float] = []
    if isinstance(body, dict):
        value = _seconds(body.get("retry_after"))
        if value is not None:
            delays.append(value)
    header = headers.get("Retry-After")
    value = _seconds(header)
    if value is not None:
        delays.append(value)
    elif header:
        try:
            date = parsedate_to_datetime(header)
            if date.tzinfo is None:
                date = date.replace(tzinfo=UTC)
            delays.append(max(0, (date - datetime.now(UTC)).total_seconds()))
        except (ValueError, TypeError, OverflowError):
            pass
    for name in ("X-RateLimit-Reset-After",):
        value = _seconds(headers.get(name))
        if value is not None:
            delays.append(value)
    for name in ("X-Rate-Limit-Reset", "X-RateLimit-Reset"):
        value = _seconds(headers.get(name))
        if value is not None:
            delays.append(max(0, value - time.time()))
    return max(delays) if delays else None


class HttpClient:
    def __init__(
        self, user_agent: str, *, timeout: float = 25, max_bytes: int = 4 * 1024 * 1024
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.opener = build_opener(_NoRedirect())
        self.cooldowns: dict[str, float] = {}

    def request_json(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        parts = urlsplit(url)
        service = parts.hostname or "HTTP service"
        origin = f"{parts.scheme}://{parts.netloc}"
        remaining = self.cooldowns.get(origin, 0) - time.monotonic()
        if remaining > 0:
            raise HttpError(429, service, remaining)
        request_headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        if headers:
            request_headers.update(headers)
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = Request(url, data=data, headers=request_headers, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(self.max_bytes + 1)
                if len(raw) > self.max_bytes:
                    raise HttpError(None, service)
                if (
                    response.headers.get("X-RateLimit-Remaining") == "0"
                    or response.headers.get("X-Rate-Limit-Remaining") == "0"
                ):
                    delay = retry_delay(response.headers)
                    if delay is not None:
                        self.cooldowns[origin] = time.monotonic() + delay
                if method == "DELETE" and getattr(response, "status", None) == 204:
                    return {}
                result = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(result, dict):
                    raise HttpError(None, service)
                return result
        except HTTPError as exc:
            body = None
            try:
                raw = exc.read(self.max_bytes + 1)
                if len(raw) <= self.max_bytes:
                    body = json.loads(raw)
            except (ValueError, OSError, HTTPException):
                pass
            finally:
                exc.close()
            delay = retry_delay(exc.headers, body)
            if exc.code == 429 and delay is not None:
                self.cooldowns[origin] = time.monotonic() + delay
            raise HttpError(exc.code, service, delay) from None
        except (URLError, TimeoutError, ConnectionError, OSError, ValueError, HTTPException):
            # Exception strings and server bodies can include tokens/URLs. Never log them.
            raise HttpError(None, service) from None
