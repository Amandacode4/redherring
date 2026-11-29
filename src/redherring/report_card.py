"""`company_report_card`: one view combining every tool, with both scores."""

from __future__ import annotations

from redherring import concalls, ipo_money, prospectus
from redherring.analysis.scoring import (
    CREDIBILITY_FORMULA,
    RISK_FORMULA,
    credibility_score,
    prospectus_risk_score,
)
from redherring.models import (
    Finding,
    PromiseStatus,
    ReportCard,
    ResponseStatus,
    Severity,
    TimelinePoint,
)
from redherring.sources.cache import Cache


def company_report_card(query: str, cache: Cache | None = None) -> ReportCard:
    cache = cache or Cache()
    scan = prospectus.scan_prospectus(query, cache=cache)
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
    cred = credibility_score(card.counts)
    for c in card.checks:
        if c.status in (PromiseStatus.MISSED, PromiseStatus.DROPPED):
            findings.append(
                Finding(
                    source_tool="check_promises",
                    severity=Severity.MEDIUM,
                    summary=f'Promise {c.status.value}: "{c.promise.statement[:200]}" '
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
    for c in svd.contradictions:
        findings.append(
            Finding(
                source_tool="say_vs_do",
                severity=Severity.MEDIUM,
                summary=c.explanation,
                citations=[c.statement_citation, c.action.citation],
            )
        )

    money = ipo_money.trace_ipo_money(query, cache=cache)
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

    order = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}
    findings.sort(key=lambda f: order[f.severity])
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
    )
