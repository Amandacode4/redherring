"""`scan_prospectus` pipeline: pick the offer document, parse it once, run the checks."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from redherring import jobs, lookup
from redherring.analysis.red_flags import ProspectusData, run_checks
from redherring.models import (
    Company,
    DocType,
    Document,
    ProspectusScan,
    ResponseStatus,
)
from redherring.parsing import offer
from redherring.parsing.financials import extract_financials
from redherring.parsing.pdf import extract_pages
from redherring.parsing.sections import locate_drhp_sections
from redherring.sources import sebi
from redherring.sources.cache import Cache, user_file
from redherring.sources.http import SourceUnavailable
from redherring.sources.website import website_from_text

PARSER_VERSION = "13"  # bump to invalidate cached parses after parser changes

# The final prospectus has prices and amounts filled in; the RHP leaves them as [●].
_PREFERENCE = [DocType.PROSPECTUS, DocType.RHP, DocType.DRHP]


def choose_document(docs: list[Document], listing_date: dt.date | None = None) -> Document | None:
    """Best offer document. With a listing date, only filings from the 2 years before listing
    count, so an older abandoned IPO attempt by the same company is never picked."""
    if listing_date:
        # SEBI sometimes posts the final prospectus weeks after listing.
        lo, hi = listing_date - dt.timedelta(days=730), listing_date + dt.timedelta(days=60)
        docs = [d for d in docs if d.date is None or lo <= d.date <= hi]
    for t in _PREFERENCE:
        main = [
            d
            for d in docs
            if d.doc_type == t and not re.search(r"(?i)addendum|corr?igendum", d.title)
        ]
        if main:
            return max(main, key=lambda d: d.date or 0)  # type: ignore[arg-type,return-value]
    return None


def _detect_type(first_pages: str) -> DocType:
    t = first_pages.upper()
    if "DRAFT RED HERRING" in t:
        return DocType.DRHP
    if "RED HERRING PROSPECTUS" in t:
        return DocType.RHP
    return DocType.PROSPECTUS


def parse_offer_document(
    path: Path, source_doc: str, doc_type: DocType | None, url: str | None
) -> tuple[ProspectusData, list[str]]:
    pdf = extract_pages(path)
    notes = []
    if len(pdf.empty_pages) > pdf.page_count / 4:
        notes.append(
            f"{len(pdf.empty_pages)} of {pdf.page_count} pages have no extractable text "
            "(scanned images?); results may be incomplete."
        )
    doc_type = doc_type or _detect_type(pdf.text_range(1, min(3, pdf.page_count)))
    secs = locate_drhp_sections(pdf)
    data = ProspectusData(
        source_doc=source_doc,
        doc_type=doc_type,
        url=url,
        financials=extract_financials(path, pdf, secs),
        offer=offer.offer_structure(pdf, secs),
        promoter=offer.promoter_holding(pdf, secs),
        objects=offer.objects_of_issue(pdf, secs),
        contingent=offer.contingent_liabilities(pdf, secs),
        litigation=offer.litigation_summary(pdf, secs),
        rpt=offer.related_party_summary(pdf, secs, str(path)),
        concentration=offer.concentration(pdf, secs),
        offer_price=offer.offer_price(pdf),
        is_lender=offer.is_lender(pdf, secs),
        no_promoter=offer.has_no_promoter(pdf),
        website=website_from_text(
            pdf.text_range(1, min(3, pdf.page_count)), source_doc.split(" - ")[0]
        ),  # fmt: skip
    )
    if data.no_promoter:
        data.promoter = None
        data.selling_investors = offer.selling_holders(pdf, secs)
    if data.offer:
        notes += data.offer.notes
    return data, notes


def load_prospectus(
    company: Company | None,
    documents: list[Document],
    pdf_path: str | None = None,
    cache: Cache | None = None,
) -> tuple[ProspectusData | None, Document | None, list[str]]:
    """Locate, download (cached) and parse the best available offer document."""
    cache = cache or Cache()
    notes: list[str] = []
    name = company.name if company else "user-supplied"
    if pdf_path:
        f = user_file(pdf_path)
        doc = Document(doc_type=DocType.PROSPECTUS, title=f.path.name, local_path=str(f.path))
        data, n = parse_offer_document(f.path, f.path.name, None, None)
        doc.doc_type = data.doc_type
        return data, doc, [f.note or ""] + n

    doc = choose_document(documents, company.listing_date if company else None)
    if doc is None:
        return (
            None,
            None,
            [
                "No DRHP/RHP/prospectus found on SEBI for this company. "
                "Pass pdf_path to scan a local copy."
            ],
        )
    filing = sebi.SebiFiling(
        title=doc.title, date=doc.date, detail_url=doc.url or "", doc_type=doc.doc_type
    )
    parsed_name = f"{sebi.filing_filename(filing)}.v{PARSER_VERSION}.json"
    if hit := cache.get(name, "parsed", parsed_name):  # parsed before (or bundled)
        data = ProspectusData.model_validate_json(hit.path.read_text())
        _remember_website(name, data, cache)
        return data, doc, notes
    try:
        fetched = sebi.download_filing(name, filing, cache)
    except SourceUnavailable as e:
        return None, doc, [f"Could not download {doc.title} ({e}). Pass pdf_path instead."]
    if fetched.note:
        notes.append(fetched.note)
    doc.local_path = str(fetched.path)

    parsed_name = f"{fetched.path.name}.v{PARSER_VERSION}.json"
    hit = cache.get(name, "parsed", parsed_name)
    if hit:
        return ProspectusData.model_validate_json(hit.path.read_text()), doc, notes
    jobs.progress("prospectus downloaded")
    data, n = parse_offer_document(fetched.path, doc.title, doc.doc_type, doc.url)
    jobs.progress("prospectus read")
    cache.put(name, "parsed", parsed_name, data.model_dump_json().encode())
    _remember_website(name, data, cache)
    return data, doc, notes + n


def _remember_website(name: str, data: ProspectusData, cache: Cache) -> None:
    """Record the company's website (from the offer document's cover) for the IR source."""
    hit = cache.get(name, "website", "domain.txt")
    if data.website and (not hit or hit.path.read_text().strip() != data.website):
        cache.put(name, "website", "domain.txt", data.website.encode())


def prospectus_facts(company: Company, cache: Cache) -> ProspectusData | None:
    """The parsed offer document (cached), or None."""
    try:
        found = lookup.find_company(company.nse_symbol or company.name, cache=cache)
        data, _, _ = load_prospectus(company, found.documents, None, cache)
        return data
    except Exception:  # noqa: BLE001
        return None


def ensure_website(company: Company, cache: Cache) -> None:
    """Make sure the company's website is known (it comes from the offer document)."""
    if company is None or cache.get(company.name, "website", "domain.txt"):
        return
    try:
        found = lookup.find_company(company.nse_symbol or company.name, cache=cache)
        load_prospectus(company, found.documents, None, cache)
    except Exception:  # noqa: BLE001 - without a prospectus we just don't know the site
        return


def scan_prospectus(
    query: str, pdf_path: str | None = None, cache: Cache | None = None
) -> ProspectusScan:
    cache = cache or Cache()
    found = lookup.find_company(query, cache=cache)
    if found.company is None and not pdf_path:
        return ProspectusScan(status=ResponseStatus.NOT_FOUND, notes=found.notes)
    try:
        data, doc, notes = load_prospectus(found.company, found.documents, pdf_path, cache)
    except FileNotFoundError as e:
        return ProspectusScan(
            status=ResponseStatus.NOT_FOUND, company=found.company, notes=[str(e)]
        )
    notes = [n for n in notes if n]
    if data is None:
        return ProspectusScan(
            status=ResponseStatus.PARTIAL, company=found.company, document=doc, notes=notes
        )
    results = run_checks(data)
    flags = [r.flag for r in results if r.flag]
    order = {"high": 0, "medium": 1, "low": 2}
    flags.sort(key=lambda f: order[f.severity])
    skipped = {r.check_id: r.skipped for r in results if r.skipped}
    if data.financials.missing:
        notes.append("Could not read: " + ", ".join(data.financials.missing) + ".")
    return ProspectusScan(
        status=ResponseStatus.PARTIAL if skipped else ResponseStatus.OK,
        company=found.company,
        document=doc,
        flags=flags,
        checks_run=[r.check_id for r in results if not r.skipped],
        checks_skipped=skipped,
        notes=notes,
    )
