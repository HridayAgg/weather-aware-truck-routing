"""Shared HTTP helper: timeouts, retries with backoff and typed errors."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from ..errors import UpstreamError, UpstreamTimeout

logger = logging.getLogger(__name__)

USER_AGENT = "HaulSafe/1.0 (assessment demo)"
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
MAX_RETRIES = 2
BACKOFF_S = 0.5

sleep = time.sleep  # indirection so tests can skip the waiting


def build_client() -> httpx.Client:
    """One pooled client shared by all providers (thread-safe)."""
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        follow_redirects=True,
    )


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    service: str,
    timeout: float,
    **kwargs: Any,
) -> Any:
    """Send a request, retrying 429/5xx and transport errors; return parsed JSON.

    Raises :class:`UpstreamTimeout` / :class:`UpstreamError` with a readable message.
    4xx answers (other than 429) are not retried and are returned to the caller as
    :class:`UpstreamError` carrying the upstream reason.
    """
    last_error: UpstreamError | None = None
    for attempt in range(MAX_RETRIES + 1):
        if attempt:
            sleep(BACKOFF_S * 2 ** (attempt - 1))
        try:
            response = client.request(method, url, timeout=timeout, **kwargs)
        except httpx.TimeoutException:
            last_error = UpstreamTimeout(f"{service} timed out. Please try again.")
            logger.warning("%s timeout (attempt %d)", service, attempt + 1)
            continue
        except httpx.HTTPError as exc:
            last_error = UpstreamError(f"{service} is unreachable ({exc.__class__.__name__}).")
            logger.warning("%s transport error %r (attempt %d)", service, exc, attempt + 1)
            continue
        if response.status_code in RETRY_STATUSES:
            last_error = UpstreamError(f"{service} is busy or unavailable (HTTP {response.status_code}).")
            logger.warning("%s HTTP %d (attempt %d)", service, response.status_code, attempt + 1)
            continue
        if response.status_code >= 400:
            raise HttpStatusError(service, response.status_code, _reason(response))
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamError(f"{service} returned an unreadable response.") from exc
    assert last_error is not None
    raise last_error


class HttpStatusError(UpstreamError):
    """A non-retryable 4xx from an upstream, so callers can tell "bad input" from "down"."""

    def __init__(self, service: str, status_code: int, reason: str) -> None:
        super().__init__(f"{service} rejected the request: {reason}")
        self.upstream_status = status_code
        self.reason = reason


def _reason(response: httpx.Response) -> str:
    try:
        body = response.json()
        return str(body.get("reason") or body.get("error") or body.get("error_message") or body)[:200]
    except (ValueError, AttributeError):
        return f"HTTP {response.status_code}"
