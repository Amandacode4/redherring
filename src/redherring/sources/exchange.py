"""NSE / BSE: company master list and corporate announcements.

Status of sources (verified 2026-11-28):
- NSE equity master CSV (archives host) is reachable with a normal User-Agent. We use it
  to resolve names/symbols, cached for a day.
- NSE announcements API (www.nseindia.com/api/corporate-announcements) answers httpx
  after a plain GET of the homepage sets cookies (curl without cookies gets 403). It
  returns ~2 years of announcements as a JSON list; fields used: `desc` (NSE category),
  `attchmntText`, `attchmntFile` (PDF URL), `an_dt` ("24-Nov-2026 12:37:35").
  Responses are cached for a day; when NSE refuses us we fall back to the cached copy,
  then to the curated demo manifest. We do not try to defeat bot protection.
- BSE API (api.bseindia.com) rejects scripted clients (Akamai 403). Not used for now.
- Attachments themselves are on nsearchives.nseindia.com / bseindia.com/xml-data and can
  often be downloaded directly once you have the URL (e.g. from a user or the manifest).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
from difflib import SequenceMatcher

from redherring.models import Company, DocType, Document
from redherring.sources.cache import Cache, DemoManifest, load_demo_manifests, slugify
from redherring.sources.http import SourceUnavailable, new_client, request

NSE_EQUITY_LIST = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_ANNOUNCEMENTS = "https://www.nseindia.com/api/corporate-announcements?index=equities&symbol={}"

# Not documents we analyse: meeting schedules, audio links, newspaper copies, etc.
_SKIP = re.compile(r"schedule|intimation|audio|recording|newspaper|trading window", re.I)
_PLEDGE = re.compile(r"\bpledg|creation of encumbrance|invocation|release of encumbrance", re.I)


def classify_announcement(desc: str, text: str = "") -> DocType | None:
    """Map an NSE announcement (category `desc` + `attchmntText`) to a DocType, or None."""
    both = f"{desc} {text}"
    if desc.lower().startswith("copy of newspaper"):
        return None
    if re.search(r"transcript", both, re.I):
        return DocType.CONCALL_TRANSCRIPT
    if _PLEDGE.search(both):
        return DocType.PLEDGE_DISCLOSURE
    if re.search(r"takeover regulations|insider trading|regulation 7\(2\)", both, re.I):
        return DocType.INSIDER_DISCLOSURE
    if re.search(r"monitoring agency", both, re.I):
        return DocType.MONITORING_AGENCY_REPORT
    if re.search(r"deviation|variation|reg(?:ulation|\.)\s*32", both, re.I):
        return DocType.DEVIATION_STATEMENT
    if _SKIP.search(text):
        return None
    if re.search(r"investor presentation", both, re.I):
        return DocType.INVESTOR_PRESENTATION
    if re.search(r"shareholding pattern", both, re.I):
        return DocType.SHAREHOLDING_PATTERN
    if re.search(r"financial result", both, re.I) and re.search(
        r"outcome of board meeting|financial result", desc, re.I
    ):
        return DocType.QUARTERLY_RESULTS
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
        "_nse",
        "master",
        "EQUITY_L.csv",
        _download,
        url=NSE_EQUITY_LIST,
        max_age=dt.timedelta(days=1),
    )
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


def parse_nse_announcements(rows: list[dict]) -> list[Document]:
    """Turn NSE announcement JSON rows into Documents we care about, newest first."""
    docs = []
    for r in rows:
        desc, text = r.get("desc") or "", r.get("attchmntText") or ""
        doc_type = classify_announcement(desc, text)
        if doc_type is None:
            continue
        try:
            date = dt.datetime.strptime(r["an_dt"][:11], "%d-%b-%Y").date()
        except (KeyError, TypeError, ValueError):
            date = None
        title = (
            re.sub(
                r"^.*? has (?:informed|submitted to) the Exchange (?:about|regarding) ", "", text
            ).strip(" '.")
            or desc
        )
        docs.append(
            Document(
                doc_type=doc_type,
                title=title[:200],
                date=date,
                url=r.get("attchmntFile") or None,
                source="NSE",
            )
        )
    return sorted(docs, key=lambda d: d.date or dt.date.min, reverse=True)


def fetch_nse_announcements(
    symbol: str, cache: Cache | None = None
) -> tuple[list[Document], str | None]:
    """NSE announcements for `symbol`, cached daily. Returns (documents, degradation note)."""
    cache = cache or Cache()
    url = NSE_ANNOUNCEMENTS.format(symbol)

    def _download() -> bytes:
        with new_client(headers={"Accept": "application/json"}) as client:
            request(client, "GET", "https://www.nseindia.com/")  # cookie bootstrap
            resp = request(client, "GET", url, headers={"Referer": "https://www.nseindia.com/"})
        try:
            rows = resp.json()
        except ValueError as e:
            raise SourceUnavailable(f"NSE announcements for {symbol} were not JSON") from e
        if not isinstance(rows, list):
            raise SourceUnavailable(f"NSE announcements for {symbol}: unexpected shape")
        return json.dumps(rows).encode()

    fetched = cache.fetch(
        symbol,
        "nse_announcements",
        "announcements.json",
        _download,
        url=url,
        max_age=dt.timedelta(days=1),
    )
    return parse_nse_announcements(json.loads(fetched.path.read_text())), fetched.note


def list_exchange_documents(
    company: Company, cache: Cache | None = None
) -> tuple[list[Document], list[str]]:
    """Filings for a company from every source that answers, merged and de-duplicated:
    NSE announcements (live, else cached or the bundled snapshot), the curated demo list,
    and the company's own investor-relations pages (when its website is known).

    Returns (documents, notes). Notes explain any fallback so the tool can say so.
    """
    from redherring.sources import website  # local: website imports nothing from here

    cache = cache or Cache()
    notes: list[str] = []
    docs: list[Document] = []
    if company.nse_symbol:
        try:
            got, note = fetch_nse_announcements(company.nse_symbol, cache)
            docs += got
            if note:
                notes.append(note)
        except SourceUnavailable as e:
            notes.append(f"NSE announcements unavailable ({e}).")
    if not docs and (manifest := find_demo_manifest(company)):
        docs = [d for d in manifest.documents if d.doc_type not in SEBI_TYPES]
        notes.append(f"Using curated demo document list ({len(docs)} exchange filings).")
    domain = website_domain(company, cache)
    if domain:
        web, wnotes = website.website_documents(company, domain, cache)
        notes += wnotes
        docs += web
    docs = dedupe_documents(docs)
    if not docs:
        notes.append(
            "No filings found for this company from the exchanges or its website. You can "
            "pass local PDF paths (e.g. a downloaded concall transcript) to the tools instead."
        )
    return docs, notes


def website_domain(company: Company, cache: Cache) -> str | None:
    """The company's website, recorded when its offer document was parsed."""
    hit = cache.get(company.name, "website", "domain.txt")
    return hit.path.read_text().strip() or None if hit else None


def dedupe_documents(docs: list[Document]) -> list[Document]:
    """The same filing found on several sources (or listed twice) is kept once: same URL,
    or same type and file name. The first source listed wins."""
    out, seen = [], set()
    for d in docs:
        name = (d.url or "").rsplit("/", 1)[-1].split("?")[0].lower()
        keys = {("url", d.url)} if d.url else set()
        if name:
            keys.add(("name", d.doc_type, name))
        if keys & seen:
            continue
        seen |= keys
        out.append(d)
    return out


SEBI_TYPES = {DocType.DRHP, DocType.RHP, DocType.PROSPECTUS}


# --- shareholding pattern -------------------------------------------------------------

NSE_SHAREHOLDING = (
    "https://www.nseindia.com/api/corporate-share-holdings-master?index=equities&symbol={}"
)


def parse_shareholding(rows: list[dict]) -> list[dict]:
    """[{'date': date, 'promoter_pct': float, 'url': xbrl}] from NSE's shareholding master.

    Verified 2026-11-28: each row has 'date' ("30-SEP-2026"), 'pr_and_prgrp' (promoter and
    promoter group %), 'xbrl' (link to the filing). Revised filings repeat a date; we keep
    the latest broadcast.
    """
    out: dict[dt.date, dict] = {}
    for r in rows:
        try:
            d = dt.datetime.strptime(r["date"], "%d-%b-%Y").date()
            pct = float(r["pr_and_prgrp"])
        except (KeyError, TypeError, ValueError):
            continue
        out[d] = {"date": d, "promoter_pct": pct, "url": r.get("xbrl")}
    return [out[k] for k in sorted(out)]


def fetch_shareholding(symbol: str, cache: Cache | None = None) -> tuple[list[dict], str | None]:
    cache = cache or Cache()
    url = NSE_SHAREHOLDING.format(symbol)

    def _download() -> bytes:
        with new_client(headers={"Accept": "application/json"}) as client:
            request(client, "GET", "https://www.nseindia.com/")
            resp = request(client, "GET", url, headers={"Referer": "https://www.nseindia.com/"})
        try:
            rows = resp.json()
        except ValueError as e:
            raise SourceUnavailable(f"NSE shareholding for {symbol} was not JSON") from e
        if not isinstance(rows, list):
            raise SourceUnavailable(f"NSE shareholding for {symbol}: unexpected shape")
        return json.dumps(rows).encode()

    fetched = cache.fetch(
        symbol,
        "nse_shareholding",
        "shareholding.json",
        _download,
        url=url,
        max_age=dt.timedelta(days=1),
    )
    return parse_shareholding(json.loads(fetched.path.read_text())), fetched.note


_SHP_COUNT = re.compile(
    r'<in-bse-shp:NumberOfShares\b[^>]*contextRef="(ShareholdingOfPromoterAndPromoterGroup|'
    r'ShareholdingPattern)(?:_Context)?I"[^>]*>\s*([\d.]+)\s*<'
)


def parse_shp_counts(xbrl: str) -> dict[str, int] | None:
    """Promoter-group and total share counts from a shareholding-pattern XBRL filing."""
    found = {m[1]: int(float(m[2])) for m in _SHP_COUNT.finditer(xbrl)}
    if "ShareholdingOfPromoterAndPromoterGroup" not in found or "ShareholdingPattern" not in found:
        return None
    return {"promoter_shares": found["ShareholdingOfPromoterAndPromoterGroup"],
            "total_shares": found["ShareholdingPattern"]}  # fmt: skip


def shareholding_counts(symbol: str, points: list[dict], cache: Cache | None = None) -> None:
    """Add promoter/total share counts to each shareholding point (from its XBRL; cached).

    Counts let say_vs_do tell selling (fewer promoter shares) from dilution (same shares,
    more shares in total). Points whose XBRL can't be read keep only percentages."""
    cache = cache or Cache()
    for pt in points:
        url = pt.get("url")
        if not url:
            continue
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", url.rsplit("/", 1)[-1]) + ".counts.json"
        if hit := cache.get(symbol, "shp_counts", name):
            pt.update(json.loads(hit.path.read_text()))
            continue
        try:
            with new_client() as c:
                counts = parse_shp_counts(request(c, "GET", url).text)
        except SourceUnavailable:
            continue
        if counts:
            cache.put(symbol, "shp_counts", name, json.dumps(counts).encode(), url=url)
            pt.update(counts)


DEALS_PAGE = "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"
DEALS_API = (
    "https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType={kind}"
    "&symbol={symbol}&from={f}&to={t}"
)


def fetch_deals(
    symbol: str, start: dt.date, end: dt.date, cache: Cache | None = None
) -> tuple[list[dict], str | None]:
    """NSE bulk and block deals for a symbol in [start, end].

    Verified 2026-11-29: rows have BD_DT_DATE ("16-DEC-2025"), BD_CLIENT_NAME,
    BD_BUY_SELL, BD_QTY_TRD, BD_TP_WATP (weighted average price). A past window never
    changes, so it is cached for good once fetched.
    """
    cache = cache or Cache()
    out, note = [], None
    f_, t_ = start.strftime("%d-%m-%Y"), end.strftime("%d-%m-%Y")
    for kind in ("bulk_deals", "block_deals"):
        url = DEALS_API.format(kind=kind, symbol=symbol, f=f_, t=t_)

        def _dl(u: str = url) -> bytes:
            with new_client() as c:
                request(c, "GET", DEALS_PAGE)
                r = request(c, "GET", u, headers={"Referer": DEALS_PAGE})
                json.loads(r.text)  # must be JSON, not a block page
                return r.content

        name = f"{kind}_{start}_{end}.json"
        try:
            fresh = None if end < dt.date.today() else dt.timedelta(days=1)
            got = cache.fetch(symbol, "nse_deals", name, _dl, url=url, max_age=fresh)
        except SourceUnavailable as e:
            note = f"NSE bulk/block deals unavailable ({e})."
            continue
        for r in json.loads(got.path.read_text()).get("data", []):
            try:
                out.append({
                    "kind": kind.split("_")[0],
                    "date": dt.datetime.strptime(r["BD_DT_DATE"], "%d-%b-%Y").date(),
                    "client": r.get("BD_CLIENT_NAME", "").strip(),
                    "side": r.get("BD_BUY_SELL", "").upper(),
                    "qty": int(r["BD_QTY_TRD"]),
                    "price": float(r["BD_TP_WATP"]),
                    "url": DEALS_PAGE,
                })  # fmt: skip
            except (KeyError, TypeError, ValueError):
                continue
    return sorted(out, key=lambda d: d["date"]), note


def raw_announcements(symbol: str, cache: Cache | None = None) -> list[Document]:
    """All announcements incl. ones the classifier skips (e.g. allotments), newest first."""
    cache = cache or Cache()
    hit = cache.get(symbol, "nse_announcements", "announcements.json")
    if not hit:
        return []
    out = []
    for r in json.loads(hit.path.read_text()):
        try:
            d = dt.datetime.strptime(r["an_dt"][:11], "%d-%b-%Y").date()
        except (KeyError, TypeError, ValueError):
            continue
        out.append(
            Document(
                doc_type=DocType.QUARTERLY_RESULTS,
                title=f"{r.get('desc', '')}: {r.get('attchmntText', '')}"[:250],
                date=d,
                url=r.get("attchmntFile"),
            )
        )
    return out
