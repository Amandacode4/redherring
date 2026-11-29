"""`find_company`: resolve a query to a company and list the documents we can analyse."""

from __future__ import annotations

import datetime as dt
import json
import re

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


_DOC_WORDS = {
    "prospectus",
    "rhp",
    "drhp",
    "udrhp",
    "addendum",
    "corrigendum",
    "corigendum",
    "red",
    "herring",
    "draft",
    "updated",
    "to",
    "final",
    "offer",
    "document",
}
_SUFFIXES = {"limited", "ltd", "private", "pvt", "india", "the", "and", "of"}


def name_words(name: str) -> list[str]:
    """Significant lowercase words of a company name ('Sai Silks (Kalamandir) Limited' ->
    ['sai', 'silks', 'kalamandir'])."""
    return [w for w in re.findall(r"[a-z0-9]+", name.lower()) if w not in _SUFFIXES]


def title_matches(company_name: str, title: str) -> bool:
    """Does a SEBI filing title refer to this company? Tolerates punctuation and small typos
    ('Kalamandi' vs 'Kalamandir') by comparing 5-letter prefixes of the name's words."""
    want = name_words(company_name)
    # Titles come as "X Limited - RHP" and also "Prospectus - X Limited": drop doc-type words.
    have = {w[:5] for w in name_words(title) if w not in _DOC_WORDS}
    if not want:
        return False
    hits = sum(1 for w in want if w[:5] in have)
    return want[0][:5] in have and hits >= max(1, round(0.75 * len(want)))


# Companies renamed after their IPO: SEBI's offer documents carry the old name, and no
# source we can reach maps old names to new ones (NSE's name-change list blocks scripts).
# Keep this short and factual; add entries only with a public rename announcement.
FORMER_NAMES = {
    "ETERNAL": "Zomato Limited",  # renamed Eternal Limited, Mar 2025
    "PAYTM": "One 97 Communications Limited",
}


def _sebi_documents(
    company: Company, manifest: DemoManifest | None, cache: Cache
) -> tuple[list[Document], list[str]]:
    # SEBI's search is a substring match on the title. Try the full name first (precise),
    # then the first word(s) as written, since SEBI titles vary in punctuation and typos.
    raw = company.name.split()
    full = company.name.replace("Limited", "").replace("LIMITED", "").strip()
    short = (
        " ".join(raw[:2]) if len(raw) > 2 and re.fullmatch(r"[A-Za-z0-9.'-]+", raw[1]) else raw[0]
    )

    former = FORMER_NAMES.get((company.nse_symbol or "").upper())

    def _download() -> bytes:
        found: dict[str, sebi.SebiFiling] = {}
        for q in dict.fromkeys([full, short] + ([former] if former else [])):
            for f in sebi.search_filings(q):
                if title_matches(company.name, f.title) or (
                    former and title_matches(former, f.title)
                ):
                    found.setdefault(f.detail_url, f)
            if any(f.doc_type == "prospectus" for f in found.values()):
                break  # the precise query already found the final prospectus
        filings = sorted(found.values(), key=lambda f: f.date, reverse=True)
        return json.dumps([f.model_dump(mode="json") for f in filings]).encode()

    try:
        fetched = cache.fetch(
            company.name, "sebi_search", "filings.v5.json", _download,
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

    # degraded = a source gave nothing; falling back to cached/bundled data is not
    degraded = any(
        ("unavailable" in n or "failed" in n) and "using" not in n for n in sebi_notes + exch_notes
    )
    return FindCompanyResult(
        status=ResponseStatus.PARTIAL if degraded else ResponseStatus.OK,
        notes=notes,
        company=company,
        documents=sebi_docs + exch_docs,
        candidates=candidates,
    )
