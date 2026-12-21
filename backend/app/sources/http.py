"""HTTP helpers shared by the sources: timeouts, retries with backoff, safe errors."""

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

# httpx logs full request URLs at INFO, and Adzuna puts its key in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)

TIMEOUT = httpx.Timeout(15.0, connect=5.0)
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_RETRIES = 3
BACKOFF_SECONDS = 1.0


def make_client() -> httpx.Client:
    return httpx.Client(
        timeout=TIMEOUT,
        headers={"User-Agent": "job-assistant/0.1", "Accept": "application/json"},
        follow_redirects=True,
    )


def get_json(
    client: httpx.Client,
    url: str,
    params: dict[str, Any] | None = None,
    *,
    retries: int = MAX_RETRIES,
    sleep: Callable[[float], None] | None = None,
) -> Any:
    """GET JSON, retrying timeouts, connection errors, 429 and 5xx up to `retries` times."""
    for attempt in range(retries + 1):
        last = attempt == retries
        try:
            response = client.get(url, params=params)
        except httpx.TransportError:
            if last:
                raise
        else:
            if response.status_code not in RETRY_STATUSES or last:
                response.raise_for_status()
                return response.json()
        (sleep or time.sleep)(BACKOFF_SECONDS * 2**attempt)
    raise AssertionError("unreachable")


def safe_error(exc: Exception) -> str:
    """Describe an error without URLs, params or response bodies (they can hold keys)."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.TransportError):
        return "connection error"
    return type(exc).__name__
