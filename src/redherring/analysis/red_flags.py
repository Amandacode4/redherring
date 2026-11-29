"""Deterministic prospectus red-flag checks.

Each check is a pure function `(ProspectusData) -> CheckResult`. A check either raises a
flag, passes (no flag), or is skipped with a reason (input not found in the document).

Thresholds are judgement calls, written down here so they can be challenged. They mark
things *worth checking*, not conclusions. Wording must never become buy/sell advice.
"""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel, Field

from redherring.models import Citation, DocType, RedFlag, Severity
from redherring.parsing.financials import Financials, LineItem
from redherring.parsing.offer import (
    Cited,
    Concentration,
    ContingentLiabilities,
    LitigationSummary,
    ObjectsOfIssue,
    OfferStructure,
    PromoterHolding,
    RelatedPartySummary,
)


class ProspectusData(BaseModel):
    """Everything parsed from one offer document. Crosses parsing -> analysis."""

    source_doc: str = Field(description="e.g. 'Ideaforge Technology Limited - Prospectus'")
    doc_type: DocType
    url: str | None = None
    financials: Financials
    offer: OfferStructure | None = None
    promoter: PromoterHolding | None = None
    objects: ObjectsOfIssue | None = None
    contingent: ContingentLiabilities | None = None
    litigation: LitigationSummary | None = None
    rpt: RelatedPartySummary | None = None
    concentration: list[Concentration] = Field(default_factory=list)
    offer_price: float | None = Field(default=None, description="₹ per share, final prospectus")
    is_lender: bool = Field(default=False, description="Bank / NBFC / housing finance issuer")
    no_promoter: bool = Field(
        default=False, description="The document says the company has no identifiable promoter"
    )
    website: str | None = Field(default=None, description="Company website from the cover page")
    selling_investors: PromoterHolding | None = Field(
        default=None,
        description="Combined stake of the selling shareholders (existing investors) before and "
        "after the offer, when the company has no promoter",
    )

    def cite(self, item: Cited | LineItem) -> Citation:
        return Citation(
            source_doc=self.source_doc,
            doc_type=self.doc_type,
            page=item.page,
            page_label=item.page_label,
            url=self.url,
        )


class CheckResult(BaseModel):
    check_id: str
    flag: RedFlag | None = None
    skipped: str | None = None


def _pct(a: float, b: float) -> float:
    return round(100 * a / b, 1)


def _latest(item: LineItem) -> tuple[str, float | None]:
    """Latest period by end date (may be a stub period)."""
    return max(item.values.items(), key=lambda kv: _period_sort_key(kv[0]))


def _period_sort_key(label: str) -> str:
    # "FY2023" -> "2023-03-31"; "6M to 2023-09-30" -> "2023-09-30"
    return f"{label[2:]}-03-31" if label.startswith("FY") else label.split(" to ")[-1]


# --- 1. profitable but negative operating cash flow ------------------------------------


def profit_without_cash(d: ProspectusData) -> CheckResult:
    cid = "profit_without_cash"
    if d.is_lender:
        return CheckResult(
            check_id=cid,
            skipped="Issuer is a lender: lending shows up as "
            "operating cash outflow, so this check does not apply.",
        )
    pat, cfo = d.financials.fy("pat"), dict(d.financials.fy("cfo"))
    if not pat or not cfo:
        return CheckResult(check_id=cid, skipped="Profit or operating cash flow not found.")
    last3 = [(fy, p) for fy, p in pat if fy in cfo][-3:]
    bad = [
        (fy, p, cfo[fy]) for fy, p in last3 if p and p > 0 and cfo[fy] is not None and cfo[fy] < 0
    ]
    pat_sum = sum(p or 0 for _, p in last3)
    cfo_sum = sum(cfo[fy] or 0 for fy, _ in last3)
    evidence: dict[str, float | str] = {f"pat_{fy}_cr": p or 0 for fy, p in last3}
    evidence |= {f"cfo_{fy}_cr": cfo[fy] or 0 for fy, _ in last3}
    cites = [d.cite(d.financials.items["pat"]), d.cite(d.financials.items["cfo"])]
    if bad:
        latest_fy = last3[-1][0]
        sev = Severity.HIGH if any(fy == latest_fy for fy, _, _ in bad) else Severity.MEDIUM
        years = ", ".join(
            f"{fy} (profit ₹{p:,.1f} cr, operating cash flow ₹{c:,.1f} cr)" for fy, p, c in bad
        )
        return CheckResult(
            check_id=cid,
            flag=RedFlag(
                id=cid,
                title="Reported profit, but operating cash flow was negative",
                severity=sev,
                finding=f"The company reported a profit while cash from operations was negative in "
                f"{years}. Profit not backed by cash can point to aggressive revenue recognition, "
                f"rising receivables or inventory build-up. Worth checking working-capital notes.",
                evidence=evidence,
                citations=cites,
            ),
        )
    if pat_sum > 0 and cfo_sum < 0.5 * pat_sum:
        evidence["cfo_to_pat_3y"] = round(cfo_sum / pat_sum, 2)
        return CheckResult(
            check_id=cid,
            flag=RedFlag(
                id=cid,
                title="Operating cash flow well below reported profit",
                severity=Severity.MEDIUM,
                finding=f"Over {last3[0][0]}–{last3[-1][0]} operating cash flow was only "
                f"{cfo_sum / pat_sum:.0%} of reported profit.",
                evidence=evidence,
                citations=cites,
            ),
        )
    return CheckResult(check_id=cid)


# --- 2. sharp jump right before the IPO ------------------------------------------------


def _growth(a: float | None, b: float | None) -> float | None:
    if a is None or b is None or a <= 0:
        return None
    return (b - a) / a


def pre_ipo_jump(d: ProspectusData) -> CheckResult:
    cid = "pre_ipo_jump"
    rev, pat = d.financials.fy("revenue"), dict(d.financials.fy("pat"))
    if len(rev) < 3:
        return CheckResult(check_id=cid, skipped="Fewer than 3 fiscal years of revenue found.")
    (y0, r0), (y1, r1), (y2, r2) = rev[-3:]
    g_prev, g_last = _growth(r0, r1), _growth(r1, r2)
    p1, p2 = pat.get(y1), pat.get(y2)
    evidence: dict[str, float | str] = {f"revenue_{y}_cr": v or 0 for y, v in rev[-3:]}
    evidence |= {f"pat_{y}_cr": pat[y] or 0 for y, _ in rev[-3:] if y in pat}
    cites = [d.cite(d.financials.items["revenue"])]
    if "pat" in d.financials.items:
        cites.append(d.cite(d.financials.items["pat"]))
    reasons = []
    sev = Severity.MEDIUM
    if g_prev is not None and g_last is not None:
        evidence |= {
            "revenue_growth_prev_pct": round(100 * g_prev, 1),
            "revenue_growth_last_pct": round(100 * g_last, 1),
        }
        if g_last > 0.5 and g_last > 2 * max(g_prev, 0.05):
            reasons.append(
                f"revenue growth jumped to {g_last:.0%} in {y2} from {g_prev:.0%} in {y1}"
            )
    if p1 is not None and p2 is not None:
        if p1 <= 0 < p2:
            reasons.append(
                f"the company swung from a loss (₹{p1:,.1f} cr) to a profit "
                f"(₹{p2:,.1f} cr) in {y2}, the year before listing"
            )
        elif p1 > 0 and p2 > 2 * p1 and (g_last is None or (p2 - p1) / p1 > 2 * max(g_last, 0.05)):
            reasons.append(
                f"profit more than doubled in {y2} (₹{p1:,.1f} → ₹{p2:,.1f} cr), far "
                f"faster than revenue"
            )
            sev = Severity.HIGH if g_last is not None and g_last < 0.2 else Severity.MEDIUM
    if not reasons:
        return CheckResult(check_id=cid)
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title="Sharp improvement in the last year before the IPO",
            severity=sev,
            finding="In the last full year before the offer, "
            + "; ".join(reasons)
            + ". A one-year "
            "spike right before listing can flatter valuation; check whether it is sustainable.",
            evidence=evidence,
            citations=cites,
        ),
    )


# --- 3. offer for sale share -----------------------------------------------------------


def ofs_share(d: ProspectusData) -> CheckResult:
    cid = "ofs_share"
    o = d.offer
    if not o or o.total_cr is None or not o.total_cr:
        if o and o.fresh_shares is not None and o.ofs_shares is not None:
            total = o.fresh_shares + o.ofs_shares
            share = _pct(o.ofs_shares, total) if total else None
            basis = "shares"
        else:
            return CheckResult(check_id=cid, skipped="Offer size split not found.")
    else:
        share, basis = _pct(o.ofs_cr, o.total_cr), "amount"
    if share is None:
        return CheckResult(check_id=cid, skipped="Offer size split not found.")
    evidence: dict[str, float | str] = {"ofs_share_pct": share, "basis": basis}
    if o.fresh_issue_cr is not None:
        evidence["fresh_issue_cr"] = round(o.fresh_issue_cr, 2)
    if o.ofs_cr is not None:
        evidence["ofs_cr"] = round(o.ofs_cr, 2)
    if share < 50:
        return CheckResult(check_id=cid)
    sev = Severity.HIGH if share >= 75 else Severity.MEDIUM
    whole = (
        " The entire issue is an offer for sale; the company receives no new money."
        if share >= 99.9
        else ""
    )
    inv = ""
    if d.no_promoter and d.selling_investors and d.selling_investors.post_pct is not None:
        si = d.selling_investors
        inv = (
            " The company has no promoter; the existing investors selling in the IPO hold "
            f"{si.pre_pct:.1f}% of the company before it and {si.post_pct:.1f}% after."
        )
        evidence["selling_investors_pre_pct"] = si.pre_pct
        evidence["selling_investors_post_pct"] = si.post_pct
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title="Most of the issue is existing shareholders selling",
            severity=sev,
            finding=f"{share:.0f}% of the issue (by {basis}) is an offer for sale, so that "
            f"money goes to selling shareholders, not the company.{whole}{inv} "
            "Worth checking who is selling and why.",
            evidence=evidence,
            citations=[d.cite(o)],
        ),
    )


# --- 4. promoter holding drop ----------------------------------------------------------


def promoter_drop(d: ProspectusData) -> CheckResult:
    cid = "promoter_drop"
    if d.no_promoter:
        return CheckResult(
            check_id=cid,
            skipped="Not applicable: the prospectus says the company has no identifiable "
            "promoter (no founder or parent controls it), so there is no promoter stake to "
            "track. Existing investors selling in the IPO are covered under the offer for sale.",
        )
    ph = d.promoter
    if not ph:
        return CheckResult(check_id=cid, skipped="Promoter shareholding table not found.")
    if ph.post_pct is None:
        return CheckResult(
            check_id=cid,
            skipped="The document states only pre-offer promoter "
            "holding; post-offer holding not given in the summary table.",
        )
    drop = round(ph.pre_pct - ph.post_pct, 2)
    evidence = {"promoter_pre_pct": ph.pre_pct, "promoter_post_pct": ph.post_pct, "drop_pp": drop}
    if drop >= 15:
        sev = Severity.HIGH
    elif drop >= 7.5 or ph.post_pct < 30:
        sev = Severity.MEDIUM
    else:
        return CheckResult(check_id=cid)
    low = f" Post-offer promoter holding of {ph.post_pct:.1f}% is low." if ph.post_pct < 30 else ""
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title="Promoter stake falls sharply through the IPO",
            severity=sev,
            finding="Promoter and promoter-group holding goes from "
            f"{ph.pre_pct:.2f}% before the offer "
            f"to {ph.post_pct:.2f}% after it, a drop of {drop:.1f} percentage points.{low}",
            evidence=evidence,
            citations=[d.cite(ph)],
        ),
    )


# --- 5. leverage vs debt repayment from proceeds ---------------------------------------


def debt_vs_proceeds(d: ProspectusData) -> CheckResult:
    cid = "debt_vs_proceeds"
    if d.is_lender:
        return CheckResult(
            check_id=cid,
            skipped="Not applicable: the company is a lender (bank, NBFC or housing finance), "
            "and borrowing money to lend it out is its business, so high debt is normal.",
        )
    fin = d.financials
    if "total_borrowings" not in fin.items or "net_worth" not in fin.items:
        return CheckResult(check_id=cid, skipped="Borrowings or net worth not found.")
    period, debt = _latest(fin.items["total_borrowings"])
    nw = fin.items["net_worth"].values.get(period)
    if debt is None or not nw:
        return CheckResult(
            check_id=cid, skipped="Borrowings and net worth not given for the same period."
        )
    de = round(debt / nw, 2) if nw > 0 else None
    evidence: dict[str, float | str] = {
        "period": period,
        "total_borrowings_cr": round(debt, 2),
        "net_worth_cr": round(nw, 2),
    }
    if de is not None:
        evidence["debt_to_equity"] = de
    cites = [d.cite(fin.items["total_borrowings"]), d.cite(fin.items["net_worth"])]
    reasons, sev = [], Severity.MEDIUM
    if nw <= 0:
        reasons.append("net worth is negative")
        sev = Severity.HIGH
    elif de is not None and de > 1.5:
        reasons.append(f"debt-to-equity is {de:.2f}x as of {period}")
        sev = Severity.HIGH if de > 2.5 else Severity.MEDIUM
    if d.objects and d.objects.net_proceeds_cr:
        repay = d.objects.debt_repayment_cr
        evidence["debt_repayment_from_proceeds_cr"] = round(repay, 2)
        share = _pct(repay, d.objects.net_proceeds_cr)
        evidence["debt_repayment_share_of_net_proceeds_pct"] = share
        cites.append(d.cite(d.objects))
        if share >= 25:
            reasons.append(
                f"{share:.0f}% of the fresh money raised goes to repaying debt rather than growth"
            )
        if repay > 0 and debt > 0 and repay > 1.2 * debt:
            reasons.append(
                f"planned repayment (₹{repay:,.0f} cr) exceeds reported total "
                f"borrowings (₹{debt:,.0f} cr); check which loans are being repaid"
            )
            sev = Severity.HIGH
    if not reasons:
        return CheckResult(check_id=cid)
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title="Leverage and use of proceeds for debt repayment",
            severity=sev,
            finding="; ".join(r[0].upper() + r[1:] for r in reasons) + ".",
            evidence=evidence,
            citations=cites,
        ),
    )


# --- 6. customer / supplier concentration ----------------------------------------------


def concentration(d: ProspectusData) -> CheckResult:
    cid = "concentration"
    if not d.concentration:
        return CheckResult(
            check_id=cid,
            skipped="No quantified 'top N customers/suppliers = X%' "
            "statement found in risk factors, business or MD&A.",
        )
    worst = None
    for c in d.concentration:
        limit_high = 50 if c.party == "customers" else 70
        limit_med = 30 if c.party == "customers" else 50
        sev = (
            Severity.HIGH
            if c.share_pct >= limit_high
            else Severity.MEDIUM
            if c.share_pct >= limit_med
            else None
        )
        if sev and (worst is None or (sev == Severity.HIGH and worst[0] != Severity.HIGH)):
            worst = (sev, c)
    if not worst:
        return CheckResult(check_id=cid)
    sev, c = worst
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title=f"Dependence on a few {c.party}",
            severity=sev,
            finding=f"The top {c.top_n} {c.party} account for {c.share_pct:.1f}% (as stated in the "
            f'document: "{c.quote.strip()}"). Losing one of them would hurt.',
            evidence={"party": c.party, "top_n": c.top_n, "share_pct": c.share_pct},
            citations=[d.cite(c)],
        ),
    )


# --- 7. related party transactions vs revenue ------------------------------------------


def rpt_vs_revenue(d: ProspectusData) -> CheckResult:
    cid = "rpt_vs_revenue"
    if not d.rpt:
        return CheckResult(
            check_id=cid, skipped="Related party transactions summary table not readable."
        )
    rev = dict(d.financials.fy("revenue")).get(d.rpt.fiscal)
    if not rev:
        return CheckResult(check_id=cid, skipped=f"Revenue for {d.rpt.fiscal} not found.")
    share = _pct(d.rpt.transactions_cr, rev)
    evidence = {
        "fiscal": d.rpt.fiscal,
        "rpt_transactions_cr": round(d.rpt.transactions_cr, 2),
        "rpt_balances_cr": round(d.rpt.balances_cr, 2),
        "basis": d.rpt.basis,
        "revenue_cr": round(rev, 2),
        "rpt_to_revenue_pct": share,
    }
    if share < 15:
        return CheckResult(check_id=cid)
    stated = d.rpt.basis == "stated total"
    # Severity rests on transactions only. A figure we estimated by summing rows can't be
    # HIGH: it may still include things the table's total would leave out.
    sev = Severity.HIGH if stated and share >= 50 else Severity.MEDIUM
    how = ("the table's own total" if stated else
           "our sum of the table's transaction rows, an estimate")  # fmt: skip
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title="Large related party transactions",
            severity=sev,
            finding=f"Transactions with related parties (people or firms linked to the "
            f"company) in {d.rpt.fiscal} were ₹{d.rpt.transactions_cr:,.0f} cr, {share:.0f}% of "
            f"revenue ({how}). Worth checking who the counterparties are and why.",
            evidence=evidence,
            citations=[d.cite(d.rpt), d.cite(d.financials.items["revenue"])],
        ),
    )


# --- 8. contingent liabilities + litigation vs net worth -------------------------------


def contingent_vs_networth(d: ProspectusData) -> CheckResult:
    cid = "contingent_vs_networth"
    if not d.contingent and not d.litigation:
        return CheckResult(
            check_id=cid, skipped="Contingent liabilities and litigation summaries not found."
        )
    if "net_worth" not in d.financials.items:
        return CheckResult(check_id=cid, skipped="Net worth not found.")
    period, nw = _latest(d.financials.items["net_worth"])
    if not nw or nw <= 0:
        return CheckResult(check_id=cid, skipped="Net worth not positive; ratio not meaningful.")
    cl = d.contingent.total_cr if d.contingent else 0.0
    lit = d.litigation.amount_cr if d.litigation else 0.0
    # The two often overlap (tax demands appear in both), so take the larger, not the sum.
    exposure = max(cl, lit)
    share = _pct(exposure, nw)
    evidence = {
        "net_worth_period": period,
        "net_worth_cr": round(nw, 2),
        "contingent_liabilities_cr": round(cl, 2),
        "litigation_amount_cr": round(lit, 2),
        "exposure_to_net_worth_pct": share,
    }
    if d.litigation:
        evidence["litigation_cases"] = d.litigation.cases
    if share < 10:
        return CheckResult(check_id=cid)
    sev = Severity.HIGH if share >= 25 else Severity.MEDIUM
    cites = [c for c in (d.contingent, d.litigation) if c]
    return CheckResult(
        check_id=cid,
        flag=RedFlag(
            id=cid,
            title="Contingent liabilities / litigation large relative to net worth",
            severity=sev,
            finding=f"Contingent liabilities (₹{cl:,.1f} cr) and amounts involved in outstanding "
            f"litigation (₹{lit:,.1f} cr) are large against net worth of ₹{nw:,.1f} cr ({period}): "
            f"the larger of the two is {share:.0f}% of net worth. Not all of this will "
            "crystallise, "
            "but it is worth reading the litigation section.",
            evidence=evidence,
            citations=[d.cite(c) for c in cites] + [d.cite(d.financials.items["net_worth"])],
        ),
    )


CHECKS: list[Callable[[ProspectusData], CheckResult]] = [
    profit_without_cash,
    pre_ipo_jump,
    ofs_share,
    promoter_drop,
    debt_vs_proceeds,
    concentration,
    rpt_vs_revenue,
    contingent_vs_networth,
]


def run_checks(d: ProspectusData) -> list[CheckResult]:
    return [check(d) for check in CHECKS]
