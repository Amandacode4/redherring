"""Download (cached) and parse earnings-call transcripts listed in NSE announcements."""

from __future__ import annotations

import re

from redherring.models import Company, DocType, Document
from redherring.parsing.transcript import (
    Transcript,
    linked_transcript_url,
    parse_transcript,
    website_reference,
)
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable, new_client, request

PARSER_VERSION = "3"


def _download(url: str) -> bytes:
    with new_client() as client:
        resp = request(client, "GET", url)
    if not resp.content.startswith(b"%PDF"):
        raise SourceUnavailable(f"{url} did not return a PDF")
    return resp.content


def load_transcripts(
    company: Company, quarters: int = 8, cache: Cache | None = None
) -> tuple[list[Transcript], list[str]]:
    """Latest `quarters` transcripts, oldest first, plus notes about anything skipped."""
    cache = cache or Cache()
    docs, notes = exchange.list_exchange_documents(company, cache)
    docs = [d for d in docs if d.doc_type == DocType.CONCALL_TRANSCRIPT and d.url]
    out: list[Transcript] = []
    seen: set[str] = set()
    for d in docs:  # newest first
        if len(out) >= quarters:
            break
        t = _load_one(company, d, cache, notes)
        if t is None:
            continue
        key = t.quarter or (d.url or "")
        if key in seen:
            continue  # re-filed / corrected transcript for the same quarter
        seen.add(key)
        out.append(t)
    if not docs:
        notes.append("No concall transcripts found in exchange filings.")
    return list(reversed(out)), notes


def _load_one(company: Company, d: Document, cache: Cache, notes: list[str]) -> Transcript | None:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", (d.url or "").rsplit("/", 1)[-1])
    try:
        fetched = cache.fetch(
            company.name, "transcripts", name, lambda: _download(d.url or ""), url=d.url
        )
    except SourceUnavailable as e:
        notes.append(f"Transcript {d.date} not downloadable ({e}).")
        return None
    if fetched.note:
        notes.append(fetched.note)
    if link := linked_transcript_url(fetched.path):
        # Cover letter only: the transcript is on the company's website.
        try:
            fetched = cache.fetch(
                company.name, "transcripts", name + ".linked.pdf", lambda: _download(link), url=link
            )
            d = d.model_copy(update={"url": link})
        except SourceUnavailable as e:
            notes.append(f"Transcript {d.date} is only a cover letter; linked file failed ({e}).")
            return None
    parsed = cache.get(company.name, "transcripts_parsed", f"{name}.v{PARSER_VERSION}.json")
    if parsed:
        return Transcript.model_validate_json(parsed.path.read_text())
    try:
        t = parse_transcript(fetched.path, url=d.url, announced=d.date)
    except Exception as e:  # noqa: BLE001 - a broken PDF must not sink the whole tool
        notes.append(f"Transcript {d.date} could not be parsed ({type(e).__name__}).")
        return None
    if not t.turns and (ref := website_reference(fetched.path)):
        notes.append(
            f"Transcript {d.date}: the exchange filing is only a cover letter; the "
            f"transcript is on the company website ({ref}). Download it and pass it in "
            "if needed."
        )
        return None
    if not t.turns:
        notes.append(f"Transcript {d.date}: no speaker turns found (scanned or unusual format).")
        return None
    cache.put(
        company.name,
        "transcripts_parsed",
        f"{name}.v{PARSER_VERSION}.json",
        t.model_dump_json().encode(),
    )
    return t
