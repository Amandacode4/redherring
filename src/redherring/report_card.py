"""`company_report_card`: one view combining every tool, with both scores."""

from __future__ import annotations

import datetime as dt
import re

from redherring import concalls, ipo_money, jobs, prospectus
from redherring.analysis import verdicts as V
from redherring.analysis.scoring import (
    CREDIBILITY_FORMULA,
    RISK_FORMULA,
    credibility_score,
    prospectus_risk_score,
)
from redherring.models import (
    Company,
    DocType,
    Document,
    Finding,
    PromiseStatus,
    ReportCard,
    ResponseStatus,
    Severity,
    SourceDate,
    TimelinePoint,
)
from redherring.sources import exchange
from redherring.sources.cache import Cache

_SNAP = re.compile(r"bundled snapshot from (\d{4}-\d\d-\d\d)")


def _clip(text: str, n: int) -> str:
    """Shorten at a word boundary, marking the cut."""
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def company_report_card(query: str, cache: Cache | None = None) -> ReportCard:
    cache = cache or Cache()
    scan = prospectus.scan_prospectus(query, cache=cache)
    jobs.progress("prospectus scanned")
    if scan.company is None:
        return ReportCard(status=ResponseStatus.NOT_FOUND, notes=scan.notes)
    notes: list[str] = []
    findings: list[Finding] = []

    risk = prospectus_risk_score(scan.flags) if scan.checks_run else None
    for f in scan.flags:
        findings.append(
            Finding(
                source_tool="scan_prospectus",
                summary=f"{f.title}: {f.finding}",
                severity=f.severity,
                citations=f.citations,
            )
        )
    if scan.checks_skipped:
        notes.append(f"Prospectus checks skipped: {', '.join(scan.checks_skipped)}.")

    card = concalls.check_promises(query, cache=cache)
    jobs.progress("earnings-call promises checked")
    cred = credibility_score(card.counts)
    for c in card.checks:
        if c.status in (PromiseStatus.MISSED, PromiseStatus.DROPPED):
            findings.append(
                Finding(
                    source_tool="check_promises",
                    severity=Severity.MEDIUM,
                    summary=f'Promise {c.status.value}: "{_clip(c.promise.statement, 200)}" '
                    f"({c.promise.quarter}). {c.evidence[:200]}",
                    citations=[c.promise.citation, *c.citations[1:]],
                )
            )
    resolved = sum(
        card.counts.get(k, 0)
        for k in (PromiseStatus.KEPT, PromiseStatus.MISSED, PromiseStatus.DROPPED)
    )
    if cred is None:
        notes.append(
            f"Credibility score not computed: only {resolved} promise(s) with a known outcome "
            "so far (need 5)."
        )
    else:
        notes.append(f"Credibility score based on {resolved} promises with a known outcome.")

    tone = concalls.tone_drift(query, cache=cache)
    jobs.progress("tone of calls scored")
    if tone.trend and " rose " in tone.trend:
        findings.append(
            Finding(
                source_tool="tone_drift",
                severity=Severity.LOW,
                summary=tone.trend,
                citations=[q.citation for q in tone.quarters[-2:]],
            )
        )

    svd = concalls.say_vs_do(query, cache=cache)
    jobs.progress("insider actions checked")
    for c in svd.contradictions:
        findings.append(
            Finding(
                source_tool="say_vs_do",
                severity=c.severity,
                summary=c.explanation,
                citations=[c.statement_citation, c.action.citation, *c.action.evidence],
            )
        )

    money = ipo_money.trace_ipo_money(query, cache=cache)
    jobs.progress("IPO money traced")
    for d in money.deviations_reported:
        findings.append(Finding(source_tool="trace_ipo_money", severity=Severity.HIGH, summary=d))
    from redherring.ipo_money import big_cut

    for n in money.notes:
        if n.startswith("Worth checking"):
            reallocation = "changed after listing" in n
            sev = Severity.HIGH if reallocation and big_cut(money.objects) else Severity.MEDIUM
            cites = money.plan_change_citations if reallocation else []
            cites = cites or [c for o in money.objects for c in o.citations[-1:]][:2]
            findings.append(
                Finding(source_tool="trace_ipo_money", severity=sev, summary=n, citations=cites)
            )

    as_of = data_as_of(scan.company, scan.document, tone, money, cache)

    # Plain-language verdicts first (rules in analysis/verdicts.py and docs/methodology.md).
    g, gap, thumbs = V.guidance_verdict(card)
    ofs_only = any(f.id == "ofs_share" and (f.evidence or {}).get("ofs_share_pct", 0) >= 99.9
                   for f in scan.flags)  # fmt: skip
    mv, minfo = V.money_verdict(money, ofs_only=ofs_only)
    iv = V.insider_verdict(svd)
    pv = V.prospectus_verdict(scan if scan.checks_run else None, risk)
    vs = {"guidance": g, "money": mv, "insiders": iv, "prospectus": pv}
    meaning = V.what_it_means(vs, gap, thumbs)
    to_check = V.what_to_check(vs, minfo, card, svd, scan)
    plain = V.plain_findings(scan, card, svd, money, mv.reason if minfo.get("cuts") else None)
    if tone.trend and len(tone.quarters) >= 4:
        q = tone.quarters
        first = (q[0].hedging_score + q[1].hedging_score) / 2
        last = (q[-2].hedging_score + q[-1].hedging_score) / 2
        way = ("more cautious on calls than" if last > first * 1.5 else
               "less cautious on calls than" if last < first * 0.67 else
               "about as cautious on calls as")  # fmt: skip
        meaning.append(f"Tone (a weak, keyword-based signal): management now sounds {way} "
                       "when it listed.")  # fmt: skip

    # Say when any part came from the bundled snapshot or a stale cache (live fetch failed).
    # That is a successful fallback, not a partial result.
    fallbacks = {n for x in (scan, card, tone, svd, money) for n in x.notes
                 if "Live fetch failed" in n}  # fmt: skip
    snap_dates = sorted({m[1] for n in fallbacks
                         if (m := _SNAP.search(n))})  # fmt: skip
    snapshot_date = dt.date.fromisoformat(snap_dates[0]) if snap_dates else None
    if snapshot_date:
        notes.insert(0, "Live NSE fetch blocked from this host; using bundled snapshot dated "
                        f"{snapshot_date}.")  # fmt: skip
    elif fallbacks:
        notes.insert(0, sorted(fallbacks)[0])
    order = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}
    findings.sort(key=lambda f: order[f.severity])
    notes += [f"Verdict rule. {r}" for r in V.RULES]
    notes += [f"Risk score: {RISK_FORMULA}", f"Credibility score: {CREDIBILITY_FORMULA}"]
    partial = any(r.status != ResponseStatus.OK for r in (scan, card, tone, svd, money))
    return ReportCard(
        status=ResponseStatus.PARTIAL if partial else ResponseStatus.OK,
        company=scan.company,
        prospectus_risk_score=risk,
        management_credibility_score=cred,
        top_findings=findings[:10],
        notes=notes,
        promise_counts=card.counts,
        promise_timeline=sorted(
            (
                TimelinePoint(
                    quarter=c.promise.quarter,
                    status=c.status,
                    metric=c.promise.metric,
                    target=c.promise.target,
                )
                for c in card.checks
            ),
            key=lambda t: (t.quarter[-2:], t.quarter[1]),
        ),
        ipo_objects=money.objects,
        ipo_as_of=money.as_of,
        ipo_as_of_source=money.as_of_source,
        ipo_history=money.history,
        tone=tone.quarters,
        data_as_of=as_of,
        snapshot_date=snapshot_date,
        verdicts=list(vs.values()),
        what_it_means=meaning[:5],
        what_to_check=to_check,
        findings=plain,
    )


def data_as_of(company: Company, prospectus_doc: Document | None, tone, money, cache: Cache):  # noqa: ANN001, ANN201
    """The newest filing behind each part of the card (dates are filing dates)."""
    out: list[SourceDate] = []
    try:
        docs, _ = exchange.list_exchange_documents(company, cache)
    except Exception:  # noqa: BLE001 - freshness is informational; never fail the card
        docs = []

    def newest(kind: DocType) -> Document | None:
        dated = [d for d in docs if d.doc_type == kind and d.date]
        return max(dated, key=lambda d: d.date) if dated else None

    if t := newest(DocType.CONCALL_TRANSCRIPT):
        q = tone.quarters[-1].quarter if tone.quarters else None
        out.append(SourceDate(source="Latest earnings call", as_of=t.date,
                              detail=f"{q} call transcript" if q else t.title))  # fmt: skip
    r = newest(DocType.QUARTERLY_RESULTS)
    try:
        official = concalls._official(company, cache, [])
    except Exception:  # noqa: BLE001
        official = None
    quarters = [p for p in (official.points.values() if official else []) if p.months == 3]
    if quarters:
        last = max(quarters, key=lambda p: p.period_end)
        detail = "quarter ended (newest results read)"
        if r and last.filed and r.date > last.filed:
            detail += f"; the newer filing of {r.date} could not be read (scanned/garbled)"
        out.append(SourceDate(source="Latest quarterly results", as_of=last.period_end,
                              detail=detail))  # fmt: skip
    elif r:
        out.append(SourceDate(source="Latest quarterly results", as_of=r.date,
                              detail="filed; no results filing could be read"))  # fmt: skip
    if pr := newest(DocType.INVESTOR_PRESENTATION):
        out.append(SourceDate(source="Latest investor presentation", as_of=pr.date))
    if company.nse_symbol:
        try:
            rows, _ = exchange.fetch_shareholding(company.nse_symbol, cache)
            if rows:
                out.append(SourceDate(source="Shareholding pattern", as_of=rows[-1]["date"],
                                      detail="date the pattern is as of"))  # fmt: skip
        except Exception:  # noqa: BLE001
            pass
    if money.as_of:
        detail = money.as_of_source
        if any("used (100%)" in n for n in money.notes):
            detail = f"{detail}; IPO proceeds fully used by then (later reports cover other raises)"
        out.append(SourceDate(source="IPO money report", as_of=money.as_of, detail=detail))
    if prospectus_doc:
        out.append(SourceDate(source="Prospectus", as_of=prospectus_doc.date,
                              detail=prospectus_doc.doc_type.value.upper()))  # fmt: skip
    return out
