"""Shared polite HTTP client: realistic User-Agent, per-host rate limit, retries.

We do not try to get around bot protection. If a site refuses us (403/Akamai, WAF page),
callers get `SourceUnavailable` and must fall back to cached or user-supplied files.
"""

from __future__ import annotations

import time
from urllib.parse import urlparse

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
MIN_INTERVAL_S = 1.5  # between requests to the same host
RETRIES = 2
TIMEOUT_S = 30.0

_last_hit: dict[str, float] = {}

# Text that block pages contain even when they return HTTP 200.
_BLOCK_MARKERS = ("Unauthorized Request Blocked", "Access Denied", "Request Rejected")


class SourceUnavailable(Exception):
    """A remote source could not be reached or refused the request."""


def _throttle(url: str) -> None:
    host = urlparse(url).netloc
    wait = MIN_INTERVAL_S - (time.monotonic() - _last_hit.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)
    _last_hit[host] = time.monotonic()


def new_client(**kwargs) -> httpx.Client:
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"}
    headers.update(kwargs.pop("headers", {}))
    return httpx.Client(headers=headers, timeout=TIMEOUT_S, follow_redirects=True, **kwargs)


def request(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    """Rate-limited request with retries on network errors, 429 and 5xx."""
    last_err: Exception | None = None
    for attempt in range(RETRIES + 1):
        _throttle(url)
        try:
            resp = client.request(method, url, **kwargs)
        except httpx.HTTPError as e:
            last_err = e
        else:
            if resp.status_code == 429 or resp.status_code >= 500:
                last_err = SourceUnavailable(f"{url} returned HTTP {resp.status_code}")
            elif resp.status_code >= 400:
                raise SourceUnavailable(f"{url} returned HTTP {resp.status_code}")
            elif resp.headers.get("content-type", "").startswith("text/html") and any(
                m in resp.text[:5000] for m in _BLOCK_MARKERS
            ):
                raise SourceUnavailable(f"{url} served a bot-protection page")
            else:
                return resp
        time.sleep(2**attempt)
    raise SourceUnavailable(f"{url} failed after {RETRIES + 1} attempts: {last_err}")
