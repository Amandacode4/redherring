"""`trace_ipo_money`: stated objects of the issue vs reported utilisation."""

from __future__ import annotations

import re

from redherring import lookup
from redherring.models import (
    Citation,
    DocType,
    IpoMoneyTrail,
    ObjectUtilisation,
    ResponseStatus,
)
from redherring.parsing.utilisation import DeviationStatement, parse_deviation_statement
from redherring.prospectus import load_prospectus
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable, new_client, request

PARSER_VERSION = "5"
_STOP = {
    "the",
    "and",
    "for",
    "of",
    "our",
    "to",
    "in",
    "by",
    "certain",
    "towards",
    "funding",
    "purposes",
    "company",
    "subsidiary",
    "part",
    "full",
    "or",
}


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in _STOP}


def _match(obj: str, amount: float, rows: list) -> object | None:
    """Row for a stated object: same allocation amount (±1%) first, else shared words."""
    for r in rows:
        if r.allocation_cr and abs(r.allocation_cr - amount) <= 0.01 * max(amount, 1e-9):
            return r
    best, score = None, 0.0
    a = _tokens(obj)
    for r in rows:
        b = _tokens(r.object)
        if not a or not b:
            continue
        s = len(a & b) / min(len(a), len(b))
        if s > score:
            best, score = r, s
    return best if score >= 0.34 else None


def _calibrate(st: DeviationStatement, net_proceeds_cr: float) -> None:
    """Fix the unit by matching total allocation to the prospectus net proceeds.

    Statements state units inconsistently (crore vs million on the same page). If rescaling
    by 10x/100x makes the table total match the prospectus within 2%, apply it.
    """
    total = st.total_allocation_cr or sum(r.allocation_cr or 0 for r in st.rows)
    if not total:
        return
    for k in (1, 10, 100, 0.1, 0.01):
        if abs(total * k - net_proceeds_cr) <= 0.02 * net_proceeds_cr:
            if k != 1:
                for r in st.rows:
                    r.allocation_cr = (
                        round(r.allocation_cr * k, 4) if r.allocation_cr is not None else None
                    )
                    r.utilised_cr = (
                        round(r.utilised_cr * k, 4) if r.utilised_cr is not None else None
                    )
                if st.total_allocation_cr is not None:
                    st.total_allocation_cr = round(st.total_allocation_cr * k, 4)
                if st.total_utilised_cr is not None:
                    st.total_utilised_cr = round(st.total_utilised_cr * k, 4)
            return


def spending_pattern(objects: list[ObjectUtilisation]) -> list[str]:
    """Flag general corporate purposes being spent much faster than the stated objects."""
    gcp = [o for o in objects if re.search(r"(?i)general corporate", o.object)]
    core = [o for o in objects if o not in gcp and o.planned_cr and o.utilised_cr is not None]
    if not gcp or not core or gcp[0].utilised_cr is None or not gcp[0].planned_cr:
        return []
    gcp_pct = 100 * gcp[0].utilised_cr / gcp[0].planned_cr
    core_planned = sum(o.planned_cr or 0 for o in core)
    core_pct = 100 * sum(o.utilised_cr or 0 for o in core) / core_planned
    if gcp_pct >= 40 and gcp_pct >= 2 * core_pct:
        return [
            f"Worth checking: {gcp_pct:.0f}% of the general-corporate-purposes allocation "
            f"has been used, versus {core_pct:.0f}% of the money earmarked for the stated "
            "objects. The flexible bucket is being spent faster than the specific plans."
        ]
    return []


def _download(url: str) -> bytes:
    with new_client() as client:
        resp = request(client, "GET", url)
    if not resp.content.startswith(b"%PDF"):
        raise SourceUnavailable(f"{url} did not return a PDF")
    return resp.content


def load_deviation_statements(company, cache: Cache, notes: list[str], limit: int = 8):  # noqa: ANN001
    docs, _ = exchange.list_exchange_documents(company, cache)
    docs = [d for d in docs if d.doc_type == DocType.DEVIATION_STATEMENT and d.url][:limit]
    out: list[tuple[DeviationStatement, object]] = []
    for d in docs:
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", d.url.rsplit("/", 1)[-1])
        try:
            f = cache.fetch(
                company.name, "deviation", name, lambda u=d.url: _download(u), url=d.url
            )
        except SourceUnavailable as e:
            notes.append(f"Deviation statement {d.date} not downloadable ({e}).")
            continue
        parsed = cache.get(company.name, "deviation_parsed", f"{name}.v{PARSER_VERSION}.json")
        if parsed:
            st = DeviationStatement.model_validate_json(parsed.path.read_text())
        else:
            st = parse_deviation_statement(f.path, url=d.url)
            cache.put(
                company.name,
                "deviation_parsed",
                f"{name}.v{PARSER_VERSION}.json",
                st.model_dump_json().encode(),
            )
        out.append((st, d))
    return out


def trace_ipo_money(query: str, cache: Cache | None = None) -> IpoMoneyTrail:
    cache = cache or Cache()
    found = lookup.find_company(query, cache=cache)
    if found.company is None:
        return IpoMoneyTrail(status=ResponseStatus.NOT_FOUND, notes=found.notes)
    company = found.company
    notes: list[str] = []
    data, doc, pnotes = load_prospectus(company, found.documents, None, cache)
    notes += [n for n in pnotes if n]
    trail = IpoMoneyTrail(company=company)
    if data and data.offer:
        trail.fresh_issue_cr = data.offer.fresh_issue_cr
        trail.ofs_cr = data.offer.ofs_cr
    if data and data.offer and data.offer.fresh_issue_cr == 0:
        notes.append(
            "The IPO was entirely an offer for sale: the company received no proceeds, "
            "so there is nothing to trace. The money went to the selling shareholders."
        )
        trail.notes = notes
        return trail

    statements = load_deviation_statements(company, cache, notes)
    ipo = [(s, d) for s, d in statements if s.issue_type in ("IPO", "unknown")]
    other = {s.issue_type for s, _ in statements if s.issue_type not in ("IPO", "unknown")}
    if other:
        notes.append(
            f"Also found deviation statements for other fund raises ({', '.join(other)}); "
            "only IPO statements are used here."
        )
    for s, d in ipo:
        if s.deviation:
            trail.deviations_reported.append(
                f"Deviation/variation reported for quarter ended {s.quarter_ended} ({d.url})"
            )
    if data and data.objects and data.objects.net_proceeds_cr:
        for st, _ in ipo:
            _calibrate(st, data.objects.net_proceeds_cr)
    readable = [(s, d) for s, d in ipo if s.rows or s.total_utilised_cr is not None]
    readable.sort(key=lambda sd: sd[0].quarter_ended or sd[1].date, reverse=True)
    latest = readable[0] if readable else None

    unreadable: list[str] = []
    if data and data.objects:
        pcite = data.cite(data.objects)
        for item in data.objects.items:
            ou = ObjectUtilisation(
                object=item.name, planned_cr=round(item.amount_cr, 2), citations=[pcite]
            )
            if latest:
                s, d = latest
                row = _match(item.name, item.amount_cr, s.rows)
                if (
                    row
                    and row.allocation_cr is not None
                    and abs(row.allocation_cr - item.amount_cr) > 0.05 * item.amount_cr
                    and s.deviation is False
                ):
                    # Says "no deviation" but our allocation differs: we misread the columns.
                    unreadable.append(item.name)
                    row = None
                if row and row.utilised_cr is not None:
                    ou.utilised_cr = round(row.utilised_cr, 2)
                    ou.planned_by = f"utilised as of {s.quarter_ended}"
                    if row.allocation_cr is not None:
                        ou.deviation_cr = round(row.allocation_cr - item.amount_cr, 2)
                    ou.citations.append(
                        Citation(
                            source_doc=f"Statement of deviation/variation, quarter ended "
                            f"{s.quarter_ended}",
                            doc_type=DocType.DEVIATION_STATEMENT,
                            page=row.page,
                            url=s.url,
                        )
                    )
            trail.objects.append(ou)
        if unreadable:
            notes.append(
                f"Utilisation columns could not be read reliably for {len(unreadable)} "
                "object(s); left blank rather than guessed."
            )
        if latest:
            s, _ = latest
            if s.total_utilised_cr is not None and data.objects.net_proceeds_cr:
                pct = 100 * s.total_utilised_cr / data.objects.net_proceeds_cr
                notes.append(
                    f"As of {s.quarter_ended}, ₹{s.total_utilised_cr:,.1f} cr of "
                    f"₹{data.objects.net_proceeds_cr:,.1f} cr net proceeds utilised "
                    f"({pct:.0f}%)."
                )
            notes.append(
                "deviation_cr = allocation in the latest statement minus the amount in "
                "the prospectus (a non-zero value means the plan was changed)."
            )
        else:
            notes.append(
                "No readable object-wise utilisation table in the IPO deviation "
                "statements (some filers paste it as an image). Showing stated objects "
                "only; see the monitoring agency reports."
            )
    else:
        notes.append("Objects of the issue not found in the offer document.")

    if ipo and not trail.deviations_reported:
        notes.append(f"{len(ipo)} IPO deviation statement(s) reviewed; all report no deviation.")
    notes += spending_pattern(trail.objects)
    traced = any(o.utilised_cr is not None for o in trail.objects)
    trail.status = ResponseStatus.OK if traced else ResponseStatus.PARTIAL
    trail.notes = notes
    return trail
