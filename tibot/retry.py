"""Shared backoff policy for source polling and normal alert delivery."""

import random

from .http import HttpError

MAX_BACKOFF_SECONDS = 3600
PERSISTENT_ERROR_BACKOFF_SECONDS = 900
PERSISTENT_ERROR_STATUSES = frozenset({400, 401, 402, 403, 404, 456})


def retry_seconds(exc: Exception, attempts: int, *, minimum: float = 60) -> float:
    """Return a bounded exponential delay while honoring the remote retry time."""
    backoff = min(MAX_BACKOFF_SECONDS, minimum * (2 ** min(attempts, 6)))
    if isinstance(exc, HttpError):
        if exc.status in PERSISTENT_ERROR_STATUSES:
            backoff = max(backoff, PERSISTENT_ERROR_BACKOFF_SECONDS)
        if exc.retry_after is not None:
            backoff = max(backoff, exc.retry_after + 1)
    return backoff + random.uniform(0, min(5, minimum / 10))
