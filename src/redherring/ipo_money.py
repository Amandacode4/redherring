"""`trace_ipo_money`: stated objects of the issue vs reported utilisation."""

from __future__ import annotations

import datetime as dt
import json
import re

from redherring import lookup
from redherring.models import (
    Citation,
    DocType,
    IpoMoneyTrail,
    ObjectUtilisation,
    ResponseStatus,
    UtilisationPoint,
)
from redherring.parsing.monitoring import MonitoringReport, parse_monitoring_report
from redherring.parsing.utilisation import DeviationStatement, parse_deviation_statement
from redherring.prospectus import load_prospectus
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable, new_client, request

PARSER_VERSION = "8"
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
        parsed = cache.get(company.name, "deviation_parsed", f"{name}.v{PARSER_VERSION}.json")
        if parsed:  # parsed before (or bundled): no download needed
            st = DeviationStatement.model_validate_json(parsed.path.read_text())
        else:
            try:
                f = cache.fetch(
                    company.name, "deviation", name, lambda u=d.url: _download(u), url=d.url
                )
            except SourceUnavailable as e:
                notes.append(f"Deviation statement {d.date} not downloadable ({e}).")
                continue
            st = parse_deviation_statement(f.path, url=d.url)
            cache.put(
                company.name,
                "deviation_parsed",
                f"{name}.v{PARSER_VERSION}.json",
                st.model_dump_json().encode(),
            )
        out.append((st, d))
    return out


def load_monitoring_reports(company, cache: Cache, notes: list[str], limit: int = 16):  # noqa: ANN001
    """IPO sections of the monitoring agency reports, newest first."""
    docs, _ = exchange.list_exchange_documents(company, cache)
    docs = [d for d in docs if d.doc_type == DocType.MONITORING_AGENCY_REPORT and d.url][:limit]
    out: list[tuple[MonitoringReport, object]] = []
    other: set[str] = set()
    for d in docs:
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", d.url.rsplit("/", 1)[-1])
        key = f"{name}.v{PARSER_VERSION}.json"
        hit = cache.get(company.name, "monitoring_parsed", key)
        if hit:  # parsed before (or bundled): no download needed
            reports = [MonitoringReport.model_validate(r) for r in json.loads(hit.path.read_text())]
        else:
            try:
                f = cache.fetch(
                    company.name, "monitoring", name, lambda u=d.url: _download(u), url=d.url
                )
            except SourceUnavailable as e:
                notes.append(f"Monitoring agency report filed {d.date} not downloadable ({e}).")
                continue
            try:
                reports = parse_monitoring_report(f.path, url=d.url)
            except Exception as e:  # noqa: BLE001 - one bad PDF must not sink the trail
                notes.append(f"Monitoring agency report filed {d.date} unreadable ({e}).")
                continue
            cache.put(
                company.name,
                "monitoring_parsed",
                key,
                json.dumps([r.model_dump(mode="json") for r in reports]).encode(),
            )
        for r in reports:
            if r.issue_type in ("IPO", "unknown") and r.rows:
                if r.quarter_ended is None and d.date:
                    r.quarter_ended = _quarter_before(d.date)
                out.append((r, d))
            elif r.issue_type not in ("IPO", "unknown"):
                other.add(r.issue_type)
    if other:
        notes.append(
            f"Monitoring reports also cover other fund raises ({', '.join(sorted(other))});"
            " those are kept separate and not counted here."
        )
    # One report per quarter (the same report is sometimes filed twice).
    seen: dict[dt.date, tuple[MonitoringReport, object]] = {}
    for r, d in out:
        seen.setdefault(r.quarter_ended, (r, d))
    return sorted(seen.values(), key=lambda rd: rd[0].quarter_ended, reverse=True)


def _quarter_before(d: dt.date) -> dt.date:
    """Quarter end before a filing date (reports are filed within ~45 days)."""
    q_end = [
        dt.date(d.year - 1, 12, 31),
        dt.date(d.year, 3, 31),
        dt.date(d.year, 6, 30),
        dt.date(d.year, 9, 30),
        dt.date(d.year, 12, 31),
    ]
    return max(q for q in q_end if q < d)


def calibrate_report(
    r: MonitoringReport, net_proceeds_cr: float, amounts: list[float] | None = None
) -> bool:
    """Rescale a report to ₹ crore. Reports mix ₹ crore and ₹ million, so the scale is
    fixed by evidence: first the scale at which most rows equal a prospectus object amount,
    else the scale at which allocations add up to the net proceeds (reallocations keep the
    total). Returns False if neither fits."""
    rows = [x for x in r.rows if x.sn is not None]
    total = sum(x.proposed_cr for x in rows)
    if not rows:
        return False
    scales = (1, 0.1, 10, 0.01, 100)

    def hits(k: float) -> int:
        return sum(
            any(abs(x.proposed_cr * k - a) <= 0.01 * a for a in (amounts or []) if a > 0)
            for x in rows
        )

    best = max(scales, key=hits)
    chosen = best if hits(best) > 0 else None
    if chosen is None:
        chosen = next(
            (
                k
                for k in scales
                if total and abs(total * k - net_proceeds_cr) <= 0.1 * net_proceeds_cr
            ),
            None,
        )
    if chosen is None:
        return False
    if chosen != 1:
        for x in r.rows:
            x.proposed_cr = round(x.proposed_cr * chosen, 4)
            x.utilised_cr = round(x.utilised_cr * chosen, 4)
            x.unutilised_cr = round(x.unutilised_cr * chosen, 4)
    return True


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
    if not (data and data.objects):
        trail.status = ResponseStatus.PARTIAL
        trail.notes = notes + ["Objects of the issue not found in the offer document."]
        return trail
    objects = data.objects
    net = objects.net_proceeds_cr or sum(i.amount_cr for i in objects.items)

    # --- monitoring agency reports (quarterly, object-wise) -----------------------------
    mars = [
        (r, d)
        for r, d in load_monitoring_reports(company, cache, notes)
        if calibrate_report(r, net, [i.amount_cr for i in objects.items])
    ]
    skipped_q = []
    for r, _d in mars:
        if sum(1 for x in r.rows if x.sn is not None) < len(objects.items):
            skipped_q.append(str(r.quarter_ended))  # a row wasn't readable: total would be low
            continue
        trail.history.append(
            UtilisationPoint(
                quarter_ended=r.quarter_ended,
                utilised_cr=round(sum(x.utilised_cr for x in r.rows if x.sn is not None), 2),
                allocated_cr=round(sum(x.proposed_cr for x in r.rows if x.sn is not None), 2),
                source_doc=f"Monitoring agency report, quarter ended {r.quarter_ended}",
                url=r.url,
            )
        )

    if skipped_q:
        notes.append(
            f"Utilisation history omits {', '.join(skipped_q)}: a row of that report "
            "couldn't be read, so its total would be understated."
        )

    # --- Reg 32 deviation statements -------------------------------------------------------
    statements = load_deviation_statements(company, cache, notes)
    ipo = [(st, d) for st, d in statements if st.issue_type in ("IPO", "unknown")]
    for st, d in ipo:
        if st.deviation:
            trail.deviations_reported.append(
                f"Deviation/variation reported for quarter ended {st.quarter_ended} ({d.url})"
            )
        _calibrate(st, net)
    readable = sorted(
        ((st, d) for st, d in ipo if st.rows and st.quarter_ended),
        key=lambda sd: sd[0].quarter_ended,
        reverse=True,
    )
    have = {p.quarter_ended for p in trail.history}
    for st, _d in readable:
        if st.quarter_ended not in have and st.total_utilised_cr is not None:
            trail.history.append(
                UtilisationPoint(
                    quarter_ended=st.quarter_ended,
                    utilised_cr=round(st.total_utilised_cr, 2),
                    allocated_cr=st.total_allocation_cr,
                    source_doc=f"Statement of deviation, quarter ended {st.quarter_ended}",
                    url=st.url,
                )
            )
    trail.history.sort(key=lambda p: p.quarter_ended)

    # --- use the most recent source --------------------------------------------------------
    latest_mar = mars[0] if mars else None
    latest_sod = readable[0] if readable else None
    use_mar = latest_mar and (
        not latest_sod or latest_mar[0].quarter_ended >= latest_sod[0].quarter_ended
    )
    pcite = data.cite(objects)
    if use_mar:
        r, _ = latest_mar
        trail.as_of, trail.as_of_source = r.quarter_ended, "monitoring agency report"
        src = Citation(
            source_doc=f"Monitoring agency report (IPO), quarter ended {r.quarter_ended}",
            doc_type=DocType.MONITORING_AGENCY_REPORT,
            url=r.url,
        )
        numbered = sorted((x for x in r.rows if x.sn is not None), key=lambda x: x.sn)
        # Object names from section 4(i) of any report (newest first).
        names: dict[int, tuple[str, int | None, str | None]] = {}
        for rep, _ in mars:
            for sn_, nm in rep.object_names.items():
                names.setdefault(sn_, (nm, rep.cost_page, rep.url))
        for i, item in enumerate(objects.items):
            row = _match_row(item, i, numbered)
            ou = ObjectUtilisation(
                object=item.name, planned_cr=round(item.amount_cr, 2), citations=[pcite]
            )
            if row:
                numbered.remove(row)
                if row.sn in names:
                    ou.description = names[row.sn][0]
                ou.revised_cr = round(row.proposed_cr, 2)
                ou.utilised_cr = round(row.utilised_cr, 2)
                ou.deviation_cr = round(row.proposed_cr - item.amount_cr, 2)
                ou.as_of = r.quarter_ended
                ou.citations.append(src.model_copy(update={"page": row.page}))
            trail.objects.append(ou)
        for row in numbered:  # objects in the report that the prospectus didn't have
            if row.sn in names:
                label = names[row.sn][0]
            else:
                label = f"unnamed in source (monitoring agency report p.{row.page})"
            trail.objects.append(
                ObjectUtilisation(
                    object="Added after the IPO: " + label,
                    revised_cr=round(row.proposed_cr, 2),
                    utilised_cr=round(row.utilised_cr, 2),
                    as_of=r.quarter_ended,
                    citations=[src.model_copy(update={"page": row.page})],
                )
            )
    elif latest_sod:
        st, _ = latest_sod
        trail.as_of, trail.as_of_source = st.quarter_ended, "statement of deviation (Reg 32)"
        for item in objects.items:
            ou = ObjectUtilisation(
                object=item.name, planned_cr=round(item.amount_cr, 2), citations=[pcite]
            )
            row = _match(item.name, item.amount_cr, st.rows)
            if row and row.utilised_cr is not None:
                ou.utilised_cr = round(row.utilised_cr, 2)
                ou.as_of = st.quarter_ended
                if row.allocation_cr is not None:
                    ou.revised_cr = round(row.allocation_cr, 2)
                    ou.deviation_cr = round(row.allocation_cr - item.amount_cr, 2)
                ou.citations.append(
                    Citation(
                        source_doc="Statement of deviation/variation, quarter ended "
                        f"{st.quarter_ended}",
                        doc_type=DocType.DEVIATION_STATEMENT,
                        page=row.page,
                        url=st.url,
                    )
                )
            trail.objects.append(ou)
    else:
        trail.objects = [
            ObjectUtilisation(object=i.name, planned_cr=round(i.amount_cr, 2), citations=[pcite])
            for i in objects.items
        ]
        notes.append(
            "No readable utilisation disclosure (monitoring agency report or deviation "
            "statement) for the IPO; showing stated objects only."
        )

    if trail.as_of and any(o.utilised_cr is not None for o in trail.objects):
        used = sum(o.utilised_cr or 0 for o in trail.objects)
        if use_mar and trail.history:
            net = trail.history[-1].allocated_cr or net  # current allocations
        notes.insert(
            0,
            f"Utilisation as of {trail.as_of} (latest {trail.as_of_source}): "
            f"₹{used:,.1f} cr of ₹{net:,.1f} cr net proceeds used ({100 * used / net:.0f}%).",
        )
    latest_rep = latest_mar[0] if use_mar and latest_mar else None
    notes += plan_changes(trail.objects, latest_rep)
    if latest_rep and latest_rep.cost_page:
        trail.plan_change_citations = [
            Citation(
                source_doc="Monitoring agency report (IPO), cost of objects and approvals, quarter "
                f"ended {latest_rep.quarter_ended}",
                doc_type=DocType.MONITORING_AGENCY_REPORT,
                page=latest_rep.cost_page,
                url=latest_rep.url,
            )
        ]
    if ipo and not trail.deviations_reported:
        notes.append(f"{len(ipo)} IPO deviation statement(s) reviewed; none reports a deviation.")
    notes += spending_pattern(trail.objects)
    traced = any(o.utilised_cr is not None for o in trail.objects)
    trail.status = ResponseStatus.OK if traced else ResponseStatus.PARTIAL
    trail.notes = notes
    return trail


def _match_row(item, index: int, rows: list):  # noqa: ANN001, ANN202
    """Report row for a prospectus object: same amount first, else the same serial number
    (reports list objects in prospectus order)."""
    for r in rows:
        if abs(r.proposed_cr - item.amount_cr) <= 0.01 * max(item.amount_cr, 1e-9):
            return r
    return next((r for r in rows if r.sn == index + 1), None)


def _short(name: str, n: int = 70) -> str:
    name = name.removeprefix("Added after the IPO: ")
    return name if len(name) <= n else name[: n - 1].rstrip() + "…"


def plan_changes(objects: list[ObjectUtilisation], report=None) -> list[str]:  # noqa: ANN001
    """Plain-language account of allocations changed after the IPO: what was cut or added,
    where the money moved (when the monitoring report states it) and the approval cited."""
    changed = []
    for o in objects:
        if o.planned_cr is None and o.revised_cr:
            changed.append(f"added '{_short(o.object)}' (₹{o.revised_cr:,.1f} cr)")
        elif o.deviation_cr and abs(o.deviation_cr) >= max(5.0, 0.05 * (o.planned_cr or 0)):
            # (small changes, e.g. GCP topped up from issue-expense savings, are routine)
            changed.append(
                f"'{_short(o.object, 60)}' ₹{o.planned_cr:,.1f} → ₹{o.revised_cr:,.1f} cr"
            )
    if not changed:
        return []
    text = "Worth checking: the use of IPO money was changed after listing: " + "; ".join(changed)
    if report is not None and report.reallocations:
        planned = [o for o in objects if o.planned_cr is not None]
        added = [o for o in objects if o.planned_cr is None]

        def name_of(sn: int) -> str:
            if 1 <= sn <= len(planned):
                return _short(planned[sn - 1].object, 45)
            if sn in report.object_names:
                return _short(report.object_names[sn], 45)
            k = sn - len(planned) - 1
            return _short(added[k].object, 45) if 0 <= k < len(added) else f"object {sn}"

        moves = [
            f"₹{f.amount_cr:,.1f} cr from '{name_of(f.from_sn)}' to '{name_of(f.to_sn)}'"
            for f in report.reallocations
        ]
        moved = sum(f.amount_cr for f in report.reallocations)
        total = sum(o.planned_cr for o in planned)
        share = f" ({100 * moved / total:.0f}% of the ₹{total:,.1f} cr planned)" if total else ""
        text += f". In total ₹{moved:,.1f} cr was moved{share}: " + "; ".join(moves)
    if report is not None and report.approval_note:
        text += f". Approval cited in the monitoring agency report: {report.approval_note}"
    else:
        text += (
            ". Changes like this need shareholder approval; see the monitoring agency "
            "report and AGM/postal-ballot notices"
        )
    return [text + "."]


def big_cut(objects: list[ObjectUtilisation]) -> bool:
    """Severity rule: a stated object cut by at least half, or by ₹500 cr or more, after
    listing is a high-severity finding (the money raised for it went somewhere else)."""
    return any(
        o.planned_cr
        and o.revised_cr is not None
        and (o.planned_cr - o.revised_cr) >= min(500.0, 0.5 * o.planned_cr)
        for o in objects
    )
