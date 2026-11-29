"""Shared polite HTTP client: honest User-Agent, per-host rate limit, retries.

We do not try to get around bot protection. If a site refuses us (403/Akamai, WAF page),
callers get `SourceUnavailable` and must fall back to cached or user-supplied files.
"""

from __future__ import annotations

import os
import time
from urllib.parse import urlparse

import httpx

# Honest identification with a contact URL. We never pretend to be a browser.
USER_AGENT = "RedHerring/0.2 (filings research tool; +https://github.com/Amandacode4/redherring)"
MIN_INTERVAL_S = 1.5  # between requests to the same host
RETRIES = 2
TIMEOUT_S = 30.0

_last_hit: dict[str, float] = {}
# Circuit breaker: once a host refuses us (403, bot page, repeated network errors), later
# requests to it fail fast for a while, so callers fall back to cache at once instead of
# re-trying a blocked host for every tool in a report card (NSE blocks cloud IPs).
BREAKER_S = float(os.environ.get("REDHERRING_BREAKER_S", "600"))
_down_until: dict[str, float] = {}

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


def _trip(url: str, err: SourceUnavailable) -> SourceUnavailable:
    _down_until[urlparse(url).netloc] = time.monotonic() + BREAKER_S
    return err


def request(client: httpx.Client, method: str, url: str, **kwargs) -> httpx.Response:
    """Rate-limited request with retries on network errors, 429 and 5xx."""
    host = urlparse(url).netloc
    if os.environ.get("REDHERRING_OFFLINE") == "1":
        raise SourceUnavailable(f"offline mode: {host} not contacted")
    if _down_until.get(host, 0.0) > time.monotonic():
        raise SourceUnavailable(f"{host} refused an earlier request in the last few minutes")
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
            elif resp.status_code in (401, 403):
                raise _trip(url, SourceUnavailable(f"{url} returned HTTP {resp.status_code}"))
            elif resp.status_code >= 400:
                raise SourceUnavailable(f"{url} returned HTTP {resp.status_code}")
            elif resp.headers.get("content-type", "").startswith("text/html") and any(
                m in resp.text[:5000] for m in _BLOCK_MARKERS
            ):
                raise _trip(url, SourceUnavailable(f"{url} served a bot-protection page"))
            else:
                _down_until.pop(host, None)
                return resp
        time.sleep(2**attempt)
    err = SourceUnavailable(f"{url} failed after {RETRIES + 1} attempts: {last_err}")
    # trip only when the host itself is unreachable, not when one endpoint returns 5xx
    raise _trip(url, err) if isinstance(last_err, httpx.TransportError) else err
