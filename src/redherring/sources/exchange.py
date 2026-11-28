"""NSE / BSE: company master list and corporate announcements.

Status of sources (verified 2026-11-28):
- NSE equity master CSV (archives host) is reachable with a normal User-Agent. We use it
  to resolve names/symbols, cached for a day.
- NSE JSON API (www.nseindia.com/api/...) and BSE API (api.bseindia.com) are behind
  Akamai bot protection and reject scripted clients (403 / redirect loop). We try once,
  and on failure fall back to the curated demo manifest and cached files. We do not try
  to defeat the bot protection.
- Attachments themselves are on nsearchives.nseindia.com / bseindia.com/xml-data and can
  often be downloaded directly once you have the URL (e.g. from a user or the manifest).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from difflib import SequenceMatcher

from redherring.models import Company, DocType, Document
from redherring.sources.cache import Cache, DemoManifest, load_demo_manifests, slugify
from redherring.sources.http import SourceUnavailable, new_client, request

NSE_EQUITY_LIST = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_ANNOUNCEMENTS = "https://www.nseindia.com/api/corporate-announcements?index=equities&symbol={}"

_CLASSIFIERS: list[tuple[re.Pattern[str], DocType]] = [
    (re.compile(r"transcript|earnings call|conference call", re.I), DocType.CONCALL_TRANSCRIPT),
    (re.compile(r"investor presentation|analyst.*presentat", re.I), DocType.INVESTOR_PRESENTATION),
    (re.compile(r"shareholding pattern", re.I), DocType.SHAREHOLDING_PATTERN),
    (re.compile(r"pledge|encumbrance|regulation 31", re.I), DocType.PLEDGE_DISCLOSURE),
    (re.compile(r"monitoring agency", re.I), DocType.MONITORING_AGENCY_REPORT),
    (re.compile(r"deviation|variation|regulation 32", re.I), DocType.DEVIATION_STATEMENT),
    (re.compile(r"financial results|outcome of board meeting", re.I), DocType.QUARTERLY_RESULTS),
]


def classify_announcement(text: str) -> DocType | None:
    for rx, doc_type in _CLASSIFIERS:
        if rx.search(text):
            return doc_type
    return None


# --- company master -------------------------------------------------------------------


def parse_equity_list(csv_text: str) -> list[Company]:
    reader = csv.DictReader(io.StringIO(csv_text))
    out = []
    for row in reader:
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        try:
            listed = dt.datetime.strptime(row["DATE OF LISTING"], "%d-%b-%Y").date()
        except (KeyError, ValueError):
            listed = None
        out.append(
            Company(
                name=row["NAME OF COMPANY"],
                nse_symbol=row["SYMBOL"],
                isin=row.get("ISIN NUMBER") or None,
                listing_date=listed,
            )
        )
    return out


def load_equity_list(cache: Cache | None = None) -> tuple[list[Company], str | None]:
    """NSE-listed equities, cached for a day. Returns (companies, degradation note)."""
    cache = cache or Cache()

    def _download() -> bytes:
        with new_client() as client:
            return request(client, "GET", NSE_EQUITY_LIST).content

    fetched = cache.fetch(
        "_nse", "master", "EQUITY_L.csv", _download, url=NSE_EQUITY_LIST,
        max_age=dt.timedelta(days=1),
    )  # fmt: skip
    return parse_equity_list(fetched.path.read_text(encoding="utf-8-sig")), fetched.note


def _score(query: str, c: Company) -> float:
    q = query.strip().lower()
    if c.nse_symbol and q == c.nse_symbol.lower():
        return 1.0
    if q == (c.bse_code or "").lower() or q == (c.isin or "").lower():
        return 1.0
    name = slugify(c.name).replace("-", " ")
    qn = slugify(query).replace("-", " ")
    if not qn:
        return 0.0
    if name == qn:
        return 0.99
    if re.search(rf"\b{re.escape(qn)}\b", name):
        return 0.9
    return SequenceMatcher(None, qn, name).ratio() * 0.8


def match_companies(query: str, companies: list[Company], limit: int = 5) -> list[Company]:
    scored = sorted(((_score(query, c), c) for c in companies), key=lambda t: -t[0])
    return [c for s, c in scored[:limit] if s >= 0.6]


def find_demo_manifest(company: Company | str) -> DemoManifest | None:
    keys = (
        {company.lower()}
        if isinstance(company, str)
        else {(company.nse_symbol or "").lower(), slugify(company.name)}
    )
    for m in load_demo_manifests():
        names = {(m.company.nse_symbol or "").lower(), slugify(m.company.name)}
        names |= {a.lower() for a in m.aliases}
        if keys & names - {""}:
            return m
    return None


# --- announcements --------------------------------------------------------------------


def fetch_nse_announcements(symbol: str) -> list[Document]:
    """Try NSE's announcements API. Expected to raise SourceUnavailable from scripts.

    UNVERIFIED FORMAT: we could not get a response to inspect (Akamai). Field names below
    ('desc', 'attchmntText', 'attchmntFile', 'an_dt') follow what NSE's website JS reads
    and must be checked against a real response before we rely on them.
    """
    url = NSE_ANNOUNCEMENTS.format(symbol)
    with new_client(headers={"Accept": "application/json"}) as client:
        request(client, "GET", "https://www.nseindia.com/")  # cookie bootstrap
        resp = request(client, "GET", url, headers={"Referer": "https://www.nseindia.com/"})
    try:
        rows = resp.json()
    except ValueError as e:
        raise SourceUnavailable(f"NSE announcements for {symbol} were not JSON") from e
    docs = []
    for r in rows if isinstance(rows, list) else []:
        text = f"{r.get('desc', '')} {r.get('attchmntText', '')}"
        doc_type = classify_announcement(text)
        if doc_type is None:
            continue
        date = None
        if r.get("an_dt"):
            try:
                date = dt.datetime.strptime(r["an_dt"][:11], "%d-%b-%Y").date()
            except ValueError:
                date = None
        docs.append(
            Document(doc_type=doc_type, title=text.strip()[:200], date=date,
                     url=r.get("attchmntFile"))
        )  # fmt: skip
    return docs


def list_exchange_documents(company: Company) -> tuple[list[Document], list[str]]:
    """Exchange filings for a company: live if possible, else the curated demo set.

    Returns (documents, notes). Notes explain any fallback so the tool can say so.
    """
    notes: list[str] = []
    if company.nse_symbol:
        try:
            return fetch_nse_announcements(company.nse_symbol), notes
        except SourceUnavailable as e:
            notes.append(f"NSE announcements unavailable ({e}).")
    manifest = find_demo_manifest(company)
    if manifest:
        docs = [d for d in manifest.documents if d.doc_type not in SEBI_TYPES]
        notes.append(f"Using curated demo document list ({len(docs)} exchange filings).")
        return docs, notes
    notes.append(
        "No exchange filings available offline for this company. You can pass local PDF "
        "paths (e.g. a downloaded concall transcript) to the analysis tools instead."
    )
    return [], notes


SEBI_TYPES = {DocType.DRHP, DocType.RHP, DocType.PROSPECTUS}
