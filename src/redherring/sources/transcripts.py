"""Download (cached) and parse earnings-call transcripts listed in NSE announcements."""

from __future__ import annotations

import datetime as dt
import re

from pydantic import BaseModel

from redherring.models import Company, DocType, Document
from redherring.parsing.transcript import (
    Transcript,
    fiscal_quarter,
    linked_transcript_url,
    parse_transcript,
    quarter_end,
    website_reference,
)
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable, new_client, request
from redherring.sources.website import quarter_label

PARSER_VERSION = "7"


def _download(url: str) -> bytes:
    with new_client() as client:
        resp = request(client, "GET", url)
    if not resp.content.startswith(b"%PDF"):
        raise SourceUnavailable(f"{url} did not return a PDF")
    return resp.content


class Coverage(BaseModel):
    """What happened to one transcript listed in the exchange filings."""

    filed: dt.date | None
    quarter: str | None
    status: str  # "parsed", "duplicate", "website_only", "failed"
    detail: str = ""
    url: str | None = None


def load_transcripts(
    company: Company, quarters: int | None = 8, cache: Cache | None = None
) -> tuple[list[Transcript], list[str]]:
    """Latest `quarters` transcripts (None = all), oldest first, plus notes."""
    ts, notes, _ = load_transcripts_with_coverage(company, quarters, cache)
    return ts, notes


def load_transcripts_with_coverage(
    company: Company, quarters: int | None = 8, cache: Cache | None = None
) -> tuple[list[Transcript], list[str], list[Coverage]]:
    """Like load_transcripts, plus one Coverage row per listed transcript.

    Every transcript the exchange lists is accounted for: parsed, a duplicate of a quarter
    already parsed, only on the company's website, or failed (with the reason). Nothing is
    skipped silently.
    """
    cache = cache or Cache()
    docs, notes = exchange.list_exchange_documents(company, cache)
    docs = [d for d in docs if d.doc_type == DocType.CONCALL_TRANSCRIPT and d.url]
    out: list[Transcript] = []
    coverage: list[Coverage] = []
    seen: set[str] = set()
    for d in docs:  # newest first
        if quarters is not None and len(out) >= quarters:
            break
        q = quarter_label(f"{d.title} {d.url}") if d.source == "company website" else None
        if q and q in seen:
            # the same quarter's transcript is already in hand (from another source):
            # don't download a second copy just to find that out
            coverage.append(Coverage(filed=d.date, quarter=q, status="duplicate", url=d.url))
            continue
        t, cov = _load_one(company, d, cache)
        coverage.append(cov)
        if t is None:
            if cov.detail:
                notes.append(cov.detail)
            continue
        key = t.quarter or (d.url or "")
        if key in seen:
            cov.status = "duplicate"
            continue  # re-filed / corrected transcript for the same quarter
        seen.add(key)
        out.append(t)
    # A filing we couldn't read is fine when another source gave us that quarter (the same
    # transcript is usually on NSE and the company's website).
    covered = set()
    for cov in coverage:
        if cov.status in ("failed", "website_only") and cov.filed:
            guess = fiscal_quarter(cov.filed - dt.timedelta(days=50))
            if guess in seen:
                covered.add(cov.detail)
                cov.status, cov.detail = "duplicate", ""
    notes = [n for n in notes if n and n not in covered]
    if not docs:
        notes.append("No concall transcripts found in exchange filings or the company website.")
    out.sort(key=lambda t: quarter_end(t.quarter) if t.quarter else dt.date.min)
    return out, notes, coverage


def _load_one(company: Company, d: Document, cache: Cache) -> tuple[Transcript | None, Coverage]:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", (d.url or "").rsplit("/", 1)[-1])
    cov = Coverage(filed=d.date, quarter=None, status="failed", url=d.url)
    parsed = cache.get(company.name, "transcripts_parsed", f"{name}.v{PARSER_VERSION}.json")
    if parsed:  # parsed before (or bundled): no download needed
        t = Transcript.model_validate_json(parsed.path.read_text())
        cov.quarter, cov.status, cov.url = t.quarter, "parsed", t.url or d.url
        return t, cov
    status_key = f"{name}.v{PARSER_VERSION}.json"
    if known := cache.get(company.name, "transcripts_status", status_key):
        # A filing already found to be website-only or unparseable: don't refetch it.
        return None, Coverage.model_validate_json(known.path.read_text())
    try:
        fetched = cache.fetch(
            company.name, "transcripts", name, lambda: _download(d.url or ""), url=d.url
        )
    except SourceUnavailable as e:
        cov.detail = f"Transcript filed {d.date} not downloadable ({e})."
        return None, cov
    if link := linked_transcript_url(fetched.path):
        # Cover letter only, with a direct PDF link: fetch the transcript from the website.
        try:
            fetched = cache.fetch(
                company.name, "transcripts", name + ".linked.pdf", lambda: _download(link), url=link
            )
            d = d.model_copy(update={"url": link})
            cov.url = link
        except SourceUnavailable as e:
            cov.detail = f"Transcript filed {d.date} is a cover letter; linked file failed ({e})."
            return None, cov
    parsed = cache.get(company.name, "transcripts_parsed", f"{name}.v{PARSER_VERSION}.json")
    if parsed:
        t = Transcript.model_validate_json(parsed.path.read_text())
        cov.quarter, cov.status = t.quarter, "parsed"
        return t, cov
    try:
        t = parse_transcript(fetched.path, url=d.url, announced=d.date)
    except Exception as e:  # noqa: BLE001 - a broken PDF must not sink the whole tool
        cov.detail = f"Transcript filed {d.date} could not be parsed ({type(e).__name__}: {e})."
        return None, cov
    cov.quarter = t.quarter
    if not t.turns and (ref := website_reference(fetched.path)):
        cov.status = "website_only"
        cov.detail = (
            f"{t.quarter or 'Transcript'} (filed {d.date}): the exchange filing is only a cover "
            f"letter; the transcript is on the company website ({ref}). Not analysed."
        )
        cache.put(company.name, "transcripts_status", status_key, cov.model_dump_json().encode())
        return None, cov
    if not t.turns:
        cov.detail = (
            f"{t.quarter or 'Transcript'} (filed {d.date}): no speaker turns found "
            "(scanned or unusual layout). Not analysed."
        )
        cache.put(company.name, "transcripts_status", status_key, cov.model_dump_json().encode())
        return None, cov
    cache.put(
        company.name,
        "transcripts_parsed",
        f"{name}.v{PARSER_VERSION}.json",
        t.model_dump_json().encode(),
    )
    cov.status = "parsed"
    return t, cov
