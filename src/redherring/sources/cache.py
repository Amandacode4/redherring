"""On-disk cache keyed by company + doc type, plus the curated demo set.

Layout:
    data/cache/<company_slug>/<doc_type>/<filename>        (gitignored, fetched files)
    data/cache/<company_slug>/<doc_type>/<filename>.meta.json
    data/demo/<company_slug>/manifest.json                 (committed, curated)
    data/demo/<company_slug>/<files>                       (committed if small)
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from redherring.models import Company, Document
from redherring.sources import remote_store
from redherring.sources.http import SourceUnavailable

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
# Committed snapshot (demo companies' parsed data and exchange JSON), used when a file isn't
# in the local cache: lets a cloud deployment that NSE blocks still serve the demo set.
SEED_DIR = DATA_DIR / "seed"
DEMO_DIR = DATA_DIR / "demo"


class Origin(StrEnum):
    NETWORK = "network"
    CACHE = "cache"
    DEMO = "demo"
    USER_FILE = "user_file"


class Fetched(BaseModel):
    """Bytes plus where they came from, so tools can tell the user."""

    path: Path
    origin: Origin
    url: str | None = None
    fetched_at: dt.datetime | None = None
    note: str | None = Field(default=None, description="Degradation notice for the response")


def slugify(name: str) -> str:
    s = re.sub(r"\b(limited|ltd\.?)\b", "", name.lower())
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


class Cache:
    def __init__(self, root: Path = CACHE_DIR, seed: Path | None = SEED_DIR) -> None:
        self.root = root
        self.seed = seed if root == CACHE_DIR else None  # tests with a tmp root get no seed

    def path(self, company: str, doc_type: str, filename: str) -> Path:
        return self.root / slugify(company) / doc_type / filename

    def _meta_path(self, p: Path) -> Path:
        return p.with_name(p.name + ".meta.json")

    def get(self, company: str, doc_type: str, filename: str) -> Fetched | None:
        p = self.path(company, doc_type, filename)
        seeded = False
        if not p.exists() and self.seed is not None:
            p = self.seed / slugify(company) / doc_type / filename
            seeded = True
        if not p.exists() and doc_type in remote_store.PERSIST_KINDS and self.seed is not None:
            # a restarted cloud instance: fetch the parsed result from the persistent store
            remote = remote_store.get(f"{slugify(company)}/{doc_type}/{filename}")
            if remote is not None:
                p = self.path(company, doc_type, filename)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(remote)
                seeded = False
        if not p.exists():
            return None
        meta = {}
        if self._meta_path(p).exists():
            meta = json.loads(self._meta_path(p).read_text())
        return Fetched(
            path=p,
            origin=Origin.DEMO if seeded else Origin.CACHE,
            url=meta.get("url"),
            fetched_at=dt.datetime.fromisoformat(meta["fetched_at"])
            if "fetched_at" in meta
            else None,
        )

    def put(
        self, company: str, doc_type: str, filename: str, data: bytes, url: str | None = None
    ) -> Fetched:
        p = self.path(company, doc_type, filename)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        now = dt.datetime.now(dt.UTC)
        self._meta_path(p).write_text(json.dumps({"url": url, "fetched_at": now.isoformat()}))
        if doc_type in remote_store.PERSIST_KINDS and self.seed is not None:
            remote_store.put(f"{slugify(company)}/{doc_type}/{filename}", data)
        return Fetched(path=p, origin=Origin.NETWORK, url=url, fetched_at=now)

    def fetch(
        self,
        company: str,
        doc_type: str,
        filename: str,
        download: Callable[[], bytes],
        url: str | None = None,
        max_age: dt.timedelta | None = None,
        live_first: bool = True,
    ) -> Fetched:
        """Return a fresh-enough cached copy, else download; if download fails, stale cache.

        `max_age=None` means the document never changes (e.g. a filed prospectus), so any
        cached copy is used without hitting the network. Bundled-snapshot data with a max_age
        is re-fetched live first (for blocked sources it then falls back), unless
        `live_first=False`, when a fresh-enough snapshot copy is used as it is.
        """
        cached = self.get(company, doc_type, filename)
        fresh = cached is not None and (
            max_age is None
            or (cached.fetched_at and dt.datetime.now(dt.UTC) - cached.fetched_at < max_age)
        )
        # Bundled snapshot data that can go stale (max_age set) always tries live first, so
        # a response only uses the snapshot when the source is unreachable, and says so.
        if fresh and not (cached.origin == Origin.DEMO and max_age is not None and live_first):
            return cached
        try:
            return self.put(company, doc_type, filename, download(), url=url)
        except SourceUnavailable as e:
            if cached:
                when = cached.fetched_at.date().isoformat() if cached.fetched_at else "unknown"
                kind = "bundled snapshot" if cached.origin == Origin.DEMO else "cached copy"
                cached.note = f"Live fetch failed ({e}); using {kind} from {when}."
                return cached
            raise


class DemoManifest(BaseModel):
    """Curated record for a demo company: what documents we have and where they came from."""

    company: Company
    aliases: list[str] = Field(default_factory=list)
    documents: list[Document] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def load_demo_manifests(root: Path = DEMO_DIR) -> list[DemoManifest]:
    return [
        DemoManifest.model_validate_json(p.read_text())
        for p in sorted(root.glob("*/manifest.json"))
    ]


def user_file(pdf_path: str) -> Fetched:
    p = Path(pdf_path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {p}")
    return Fetched(path=p, origin=Origin.USER_FILE, note=f"Using user-supplied file {p.name}.")
