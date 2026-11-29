"""SEBI public-issue filings: find DRHP / RHP / prospectus and download the PDF.

How SEBI's site works (verified 2026-11-28; it may change):
- Listing page: /sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=<smid>
  smid 10 = Draft Offer Documents (DRHP), 11 = Red Herring (RHP), 12 = Final Offer Documents.
- Search is an XHR POST to /sebiweb/ajax/home/getnewslistinfo.jsp. Without the session
  cookie from the listing page and an X-Requested-With header, SEBI's WAF serves an
  "Unauthorized Request Blocked" page — so always open the listing first.
- Each result links to a detail page whose <iframe src="../../../web/?file=<pdf url>">
  points at the filed PDF under /sebi_data/attachdocs/.
"""

from __future__ import annotations

import datetime as dt
import html
import re
from urllib.parse import parse_qs, urljoin, urlparse

from pydantic import BaseModel

from redherring.models import DocType, Document
from redherring.sources.cache import Cache, Fetched
from redherring.sources.http import SourceUnavailable, new_client, request

BASE = "https://www.sebi.gov.in"
LISTING = BASE + "/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid={smid}"
SEARCH = BASE + "/sebiweb/ajax/home/getnewslistinfo.jsp"

SMID = {DocType.DRHP: 10, DocType.RHP: 11, DocType.PROSPECTUS: 12}
_SM_TEXT = {
    10: "Draft Offer Documents filed with SEBI",
    11: "Red Herring Documents filed with ROC",
    12: "Final Offer Documents filed with ROC",
}

_ROW = re.compile(
    r"<td>(?P<date>[A-Z][a-z]{2} \d{1,2}, \d{4})</td>\s*<td>\s*<a href='(?P<url>[^']+)'"
    r"[^>]*title=\"(?P<title>[^\"]+)\"",
    re.S,
)
_IFRAME = re.compile(r"<iframe[^>]+src='([^']+)'", re.I)
_PDF_LINK = re.compile(r"https://www\.sebi\.gov\.in/sebi_data/[^\"' ]+\.pdf", re.I)


class SebiFiling(BaseModel):
    title: str
    date: dt.date
    detail_url: str
    doc_type: DocType
    is_addendum: bool = False


def classify_title(title: str, default: DocType) -> tuple[DocType, bool]:
    t = title.upper()
    addendum = any(w in t for w in ("ADDENDUM", "CORRIGENDUM", "CORIGENDUM"))
    if re.search(r"\bU?DRHP\b|DRAFT RED HERRING", t):
        return DocType.DRHP, addendum
    if re.search(r"\bRHP\b|RED HERRING", t):
        return DocType.RHP, addendum
    if "PROSPECTUS" in t:
        return DocType.PROSPECTUS, addendum
    return default, addendum


def parse_search_results(body: str, default: DocType) -> list[SebiFiling]:
    out = []
    for m in _ROW.finditer(body):
        title = html.unescape(m["title"]).split("<br")[0].strip()
        doc_type, addendum = classify_title(title, default)
        out.append(
            SebiFiling(
                title=title,
                date=dt.datetime.strptime(m["date"], "%b %d, %Y").date(),
                detail_url=m["url"],
                doc_type=doc_type,
                is_addendum=addendum,
            )
        )
    return out


def parse_pdf_url(detail_html: str, detail_url: str) -> str | None:
    m = _IFRAME.search(detail_html)
    if m:
        src = urljoin(detail_url, html.unescape(m[1]))
        file = parse_qs(urlparse(src).query).get("file")
        if file:
            return urljoin(BASE + "/", file[0])  # older filings give a site-relative path
    m2 = _PDF_LINK.search(detail_html)
    return m2[0] if m2 else None


def search_filings(company: str, kinds: tuple[DocType, ...] = tuple(SMID)) -> list[SebiFiling]:
    """Search SEBI for offer documents mentioning `company`. Raises SourceUnavailable."""
    results: list[SebiFiling] = []
    with new_client() as client:
        for kind in kinds:
            smid = SMID[kind]
            listing = LISTING.format(smid=smid)
            request(client, "GET", listing)  # sets JSESSIONID; required by the WAF
            form = {
                "nextValue": "1",
                "next": "s",
                "search": company,
                "fromDate": "",
                "toDate": "",
                "fromYear": "",
                "toYear": "",
                "deptId": "",
                "sid": "3",
                "ssid": "15",
                "smid": str(smid),
                "ssidhidden": "15",
                "intmid": "-1",
                "sText": "Filings",
                "ssText": "Public Issues",
                "smText": _SM_TEXT[smid],
                "doDirect": "-1",
            }
            resp = request(
                client,
                "POST",
                SEARCH,
                data=form,
                headers={"Referer": listing, "X-Requested-With": "XMLHttpRequest"},
            )
            results.extend(parse_search_results(resp.text, kind))
    return sorted(results, key=lambda f: f.date, reverse=True)


def filing_to_document(f: SebiFiling) -> Document:
    return Document(doc_type=f.doc_type, title=f.title, date=f.date, url=f.detail_url)


def filing_filename(filing: SebiFiling) -> str:
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", filing.detail_url.rsplit("/", 1)[-1])
    return name.removesuffix(".html") + ".pdf"


def download_filing(company: str, filing: SebiFiling, cache: Cache | None = None) -> Fetched:
    """Download the filing's PDF (cached forever: filed documents don't change)."""
    cache = cache or Cache()
    filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", filing.detail_url.rsplit("/", 1)[-1])
    filename = filename.removesuffix(".html") + ".pdf"

    def _download() -> bytes:
        with new_client() as client:
            detail = request(client, "GET", filing.detail_url)
            pdf_url = parse_pdf_url(detail.text, filing.detail_url)
            if not pdf_url:
                raise SourceUnavailable(f"No PDF link found on {filing.detail_url}")
            pdf = request(client, "GET", pdf_url, headers={"Referer": filing.detail_url})
            if not pdf.content.startswith(b"%PDF"):
                raise SourceUnavailable(f"{pdf_url} did not return a PDF")
            return pdf.content

    return cache.fetch(company, filing.doc_type.value, filename, _download, url=filing.detail_url)
