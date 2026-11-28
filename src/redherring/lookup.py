"""`find_company`: resolve a query to a company and list the documents we can analyse."""

from __future__ import annotations

import datetime as dt
import json

from redherring.models import Company, Document, FindCompanyResult, ResponseStatus
from redherring.sources import exchange, sebi
from redherring.sources.cache import Cache, DemoManifest
from redherring.sources.http import SourceUnavailable

SEBI_SEARCH_MAX_AGE = dt.timedelta(days=1)
MAX_PER_TYPE = 12  # keep the tool response readable; analysis tools read the full list


def _cap_per_type(docs: list[Document]) -> tuple[list[Document], list[str]]:
    kept: list[Document] = []
    counts: dict[str, int] = {}
    for d in docs:  # already newest first
        counts[d.doc_type] = counts.get(d.doc_type, 0) + 1
        if counts[d.doc_type] <= MAX_PER_TYPE:
            kept.append(d)
    trimmed = {t: n for t, n in counts.items() if n > MAX_PER_TYPE}
    notes = [f"Showing latest {MAX_PER_TYPE} of {n} {t} documents." for t, n in trimmed.items()]
    return kept, notes


def _sebi_documents(
    company: Company, manifest: DemoManifest | None, cache: Cache
) -> tuple[list[Document], list[str]]:
    query = company.name.replace("Limited", "").replace("LIMITED", "").strip()

    def _download() -> bytes:
        filings = [f for f in sebi.search_filings(query) if query.lower() in f.title.lower()]
        return json.dumps([f.model_dump(mode="json") for f in filings]).encode()

    try:
        fetched = cache.fetch(
            company.name, "sebi_search", "filings.json", _download,
            url=sebi.BASE, max_age=SEBI_SEARCH_MAX_AGE,
        )  # fmt: skip
    except SourceUnavailable as e:
        if manifest:
            docs = [d for d in manifest.documents if d.doc_type in exchange.SEBI_TYPES]
            return docs, [f"SEBI search unavailable ({e}); using curated demo snapshot."]
        return [], [f"SEBI search unavailable ({e}). Pass a local prospectus PDF path instead."]
    filings = [sebi.SebiFiling.model_validate(f) for f in json.loads(fetched.path.read_text())]
    return [sebi.filing_to_document(f) for f in filings], [fetched.note] if fetched.note else []


def find_company(query: str, cache: Cache | None = None) -> FindCompanyResult:
    cache = cache or Cache()
    notes: list[str] = []

    manifest = exchange.find_demo_manifest(query.strip())
    candidates: list[Company] = []
    if manifest:
        company = manifest.company
    else:
        try:
            companies, note = exchange.load_equity_list(cache)
            if note:
                notes.append(note)
        except SourceUnavailable as e:
            return FindCompanyResult(
                status=ResponseStatus.NOT_FOUND,
                notes=[f"NSE company list unavailable ({e}) and no demo match for {query!r}."],
            )
        matches = exchange.match_companies(query, companies)
        if not matches:
            return FindCompanyResult(
                status=ResponseStatus.NOT_FOUND,
                notes=[f"No NSE-listed company matches {query!r}. Try the NSE symbol."],
            )
        company, candidates = matches[0], matches[1:]
        manifest = exchange.find_demo_manifest(company)

    sebi_docs, sebi_notes = _sebi_documents(company, manifest, cache)
    exch_docs, exch_notes = exchange.list_exchange_documents(company, cache)
    exch_docs, cap_notes = _cap_per_type(exch_docs)
    notes += sebi_notes + exch_notes + cap_notes
    if manifest:
        notes += manifest.notes

    degraded = any("unavailable" in n or "failed" in n for n in sebi_notes + exch_notes)
    return FindCompanyResult(
        status=ResponseStatus.PARTIAL if degraded else ResponseStatus.OK,
        notes=notes,
        company=company,
        documents=sebi_docs + exch_docs,
        candidates=candidates,
    )
