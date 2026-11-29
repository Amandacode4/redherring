"""Optional persistent store for parsed results, so a restarted cloud instance doesn't redo
first-time analyses. Render's free instances lose their disk on every restart.

Backend: Supabase Storage (free tier), plain REST over httpx. Enabled only when these env
vars are set (otherwise everything stays on local disk, as before):

    REDHERRING_STORE_URL   e.g. https://<project>.supabase.co
    REDHERRING_STORE_KEY   the project's service_role key (server-side secret)
    REDHERRING_STORE_BUCKET  default "redherring-cache" (create it, private)

Only small parsed outputs are stored (JSON/text), never raw PDFs. Keys mirror the local
cache layout: <company_slug>/<kind>/<filename>.
"""

from __future__ import annotations

import os

import httpx

# Parsed outputs worth keeping across restarts (not raw downloads, not short-lived lists).
PERSIST_KINDS = {
    "parsed", "transcripts_parsed", "transcripts_status", "monitoring_parsed",
    "deviation_parsed", "results_parsed", "presentations_parsed", "insider_texts",
    "website", "sebi_search", "shp_counts", "nse_deals",
}  # fmt: skip


def _cfg() -> tuple[str, str, str] | None:
    url, key = os.environ.get("REDHERRING_STORE_URL"), os.environ.get("REDHERRING_STORE_KEY")
    if not url or not key or os.environ.get("REDHERRING_OFFLINE") == "1":
        return None
    return url.rstrip("/"), key, os.environ.get("REDHERRING_STORE_BUCKET", "redherring-cache")


def enabled() -> bool:
    return _cfg() is not None


def _client(key: str) -> httpx.Client:
    return httpx.Client(headers={"Authorization": f"Bearer {key}", "apikey": key}, timeout=15)


def get(path: str) -> bytes | None:
    cfg = _cfg()
    if cfg is None:
        return None
    url, key, bucket = cfg
    try:
        with _client(key) as c:
            r = c.get(f"{url}/storage/v1/object/{bucket}/{path}")
        return r.content if r.status_code == 200 else None
    except httpx.HTTPError:
        return None


def put(path: str, data: bytes) -> bool:
    cfg = _cfg()
    if cfg is None:
        return False
    url, key, bucket = cfg
    try:
        with _client(key) as c:
            r = c.post(
                f"{url}/storage/v1/object/{bucket}/{path}",
                content=data,
                headers={"x-upsert": "true", "Content-Type": "application/octet-stream"},
            )
        return r.status_code in (200, 201)
    except httpx.HTTPError:
        return False
