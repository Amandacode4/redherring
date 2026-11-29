"""Plain-language verdicts for the report card, from published rules.

Four questions, each answered on a named scale with a one-line reason. The rules below are
the whole method; docs/methodology.md explains them in plain English and the report card's
`notes` repeat them. Nothing here is investment advice: verdicts say what the filings show
and how much weight to put on management's statements, never what to do with a stock.

1. Can you trust management's guidance? (from check_promises)
   Only targets with a known outcome count (kept, missed, dropped). Fewer than 4: "Not enough
   history". Guidance gap = average shortfall on missed targets, as % of the target.
   Reliable: met >= 75% and gap <= 10%. Unreliable: met < 50%, or gap >= 25% over 2+ misses.
   Otherwise Mixed.
2. Did the IPO money go where they said? (from trace_ipo_money)
   Moved = money taken away from the objects in the prospectus (sum of cuts), as % of the
   money planned. < 5%: As promised. < 25%: Partly changed. 25%+: Mostly changed.
   All offer for sale (no money raised): Not applicable. No utilisation report: Not enough data.
3. Are insiders' actions consistent with their words? (from say_vs_do)
   No promoter: Not applicable. Worst finding HIGH: Major concerns; MEDIUM: Some concerns;
   LOW or none: Consistent. No shareholding data at all: Not enough data.
4. How risky did the IPO prospectus look? (from scan_prospectus)
   Risk score < 25: Low. < 50: Moderate. 50+: High. With the top two reasons in plain words.
"""

from __future__ import annotations

import datetime as dt
import re
from statistics import mean

from redherring.models import (
    IpoMoneyTrail,
    PlainFinding,
    PromiseScorecard,
    PromiseStatus,
    ProspectusScan,
    SayVsDo,
    Severity,
    Verdict,
)

RULES = [
    "Guidance: Reliable if 75%+ of checkable targets were met and misses fell short by 10% "
    "or less on average; Unreliable if under half were met or misses averaged 25%+ short; "
    "otherwise Mixed; under 4 checkable targets = Not enough history.",
    "IPO money: share of the planned money moved to other uses. Under 5% = As promised, "
    "under 25% = Partly changed, 25%+ = Mostly changed.",
    "Insiders: worst say-vs-do finding HIGH = Major concerns, MEDIUM = Some concerns, "
    "otherwise Consistent; no promoter = Not applicable.",
    "Prospectus: risk score under 25 = Low, under 50 = Moderate, 50+ = High.",
]

# Words that would turn a verdict into advice. Generated text is tested against this list.
ADVICE_WORDS = re.compile(
    r"(?i)\b(buy|sell|hold|avoid|accumulate|invest in|price target|target price|"
    r"stop[- ]loss|position size|exit the stock|book profits?)\b"
)

_SHORT = [
    (r"(?i)\bcell\b|gigafactory|battery", "Battery cell plant"),
    (r"(?i)lease|licen[cs]e payment", "Lease payments"),
    (r"(?i)dark store", "Dark stores"),
    (r"(?i)research|r\s*&\s*d|product development", "R&D"),
    (r"(?i)inorganic|acquisition", "Acquisitions"),
    (r"(?i)\borganic growth", "Organic growth"),
    (r"(?i)repay|pre-?payment|indebtedness|borrowings", "Debt repayment"),
    (r"(?i)general corporate", "General corporate purposes"),
    (r"(?i)brand|marketing|promotion", "Marketing"),
    (r"(?i)technology|cloud", "Technology & cloud"),
    (r"(?i)working capital", "Working capital"),
    (
        r"(?i)capital expenditure|capex|manufacturing facility|plant|machinery",
        "New plant / equipment",
    ),
    (r"(?i)lending|onward lending|capital base|tier", "Capital for lending"),
]


def short_object_name(name: str, description: str | None = None) -> str:
    added = name.startswith("Added after the IPO:")
    body = name.removeprefix("Added after the IPO:").strip()
    text = f"{body} {description or ''}"
    label = next((lab for rx, lab in _SHORT if re.search(rx, text)), None)
    if body.lower().startswith("unnamed in source"):
        label = "Unnamed in the report"
    if label is None:
        words = re.findall(r"[A-Za-z&]+", body)[:4]
        label = " ".join(words).capitalize() if words else "Other"
    sub = re.search(r"(?i:subsidiary),?\s+([A-Z][A-Za-z]{1,12})\b", body)
    if sub and sub[1].lower() not in ("for", "the", "and"):
        label += f" ({sub[1]})"
    return label + (" (new)" if added else "")


def cr(x: float) -> str:
    """Headline rupee figure: ₹1,898 cr (exact numbers stay in the details)."""
    return f"₹{x:,.0f} cr"


def _month(d: dt.date) -> str:
    return d.strftime("%b %Y")


# --- 1. guidance -----------------------------------------------------------------------

_METRIC_GROUP = {
    "volume": "volume",
    "orders": "order",
    "revenue": "revenue",
    "revenue growth": "revenue-growth",
    "gross margin": "margin",
    "ebitda margin": "margin",
    "pat margin": "margin",
}


def guidance_verdict(card: PromiseScorecard | None) -> tuple[Verdict, float | None, list[str]]:
    """(verdict, average guidance gap %, rules of thumb per metric)."""
    q = "Can you trust management's guidance?"
    if card is None or not card.checks:
        return (
            Verdict(
                area="guidance",
                question=q,
                label="Not enough history",
                level="na",
                reason="No quantified targets found in the earnings calls we could read.",
            ),
            None,
            [],
        )
    kept = [c for c in card.checks if c.status == PromiseStatus.KEPT]
    missed = [c for c in card.checks if c.status == PromiseStatus.MISSED]
    dropped = [c for c in card.checks if c.status == PromiseStatus.DROPPED]
    resolved = len(kept) + len(missed) + len(dropped)
    gaps = [c.shortfall_pct for c in missed if c.shortfall_pct is not None]
    gap = round(mean(gaps), 1) if gaps else None
    thumbs = []
    by: dict[str, list[float]] = {}
    for c in missed:
        g = _METRIC_GROUP.get(c.promise.metric or "")
        if g and c.shortfall_pct is not None:
            by.setdefault(g, []).append(c.shortfall_pct)
    for g, vals in by.items():
        if len(vals) >= 2:
            thumbs.append(
                f"Their {g} targets have come in about {mean(vals):.0f}% below what they said."
            )
    if resolved < 4:
        return (
            Verdict(
                area="guidance",
                question=q,
                label="Not enough history",
                level="na",
                reason=(
                    f"Only {resolved} of the {len(card.checks)} quantified targets they set can "
                    "be checked so far, too few to judge."
                    if resolved
                    else f"None of the {len(card.checks)} quantified target(s) they set can be "
                    "checked yet, too few to judge."
                ),
            ),
            gap,
            thumbs,
        )
    share = len(kept) / resolved
    if share >= 0.75 and (gap is None or gap <= 10):
        label, level, tail = "Reliable", "good", "Their forecasts have mostly held up."
    elif share < 0.5 or (gap is not None and gap >= 25 and len(gaps) >= 2):
        label, level, tail = "Unreliable", "bad", "Treat their forecasts as optimistic."
    else:
        label, level, tail = "Mixed", "mixed", "Treat their forecasts as a best case."
    miss = (
        f"; the {len(missed)} misses fell short by {gap:.0f}% on average"
        if gap
        else (f"; {len(missed)} missed" if missed else "")
    )
    drop = f", {len(dropped)} quietly dropped" if dropped else ""
    reason = f"{label}: met {len(kept)} of {resolved} targets they set{miss}{drop}. {tail}"
    return (
        Verdict(
            area="guidance",
            question=q,
            label=label,
            level=level,
            reason=reason,
            supporting=f"Credibility {100 * share:.1f}/100 = {len(kept)} of {resolved} "
            "checked targets met.",
        ),
        gap,
        thumbs,
    )


# --- 2. IPO money ----------------------------------------------------------------------


def money_verdict(money: IpoMoneyTrail | None, ofs_only: bool = False) -> tuple[Verdict, dict]:
    q = "Did the IPO money go where they said?"
    info: dict = {}
    if ofs_only or (money and money.fresh_issue_cr == 0):
        return Verdict(
            area="money",
            question=q,
            label="Not applicable",
            level="na",
            reason="Not applicable: the whole IPO was existing shareholders selling "
            "their shares, so the company raised no money to track.",
        ), info
    planned = [o for o in (money.objects if money else []) if o.planned_cr]
    if not money or not money.as_of or not planned:
        return Verdict(
            area="money",
            question=q,
            label="Not enough data",
            level="na",
            reason="Not enough data: no readable report on how the IPO money was spent.",
        ), info
    total = sum(o.planned_cr for o in planned)
    cuts = [
        (o, o.planned_cr - (o.revised_cr or 0.0))
        for o in planned
        if o.revised_cr is not None and o.revised_cr < o.planned_cr - 0.5
    ]
    moved = sum(c for _, c in cuts)
    share = 100 * moved / total if total else 0.0
    used = sum(o.utilised_cr or 0 for o in planned)  # same basis as `total`
    approved = any("Approval cited" in n for n in money.notes)
    info = {
        "moved_cr": moved,
        "share_pct": share,
        "planned_cr": total,
        "cuts": cuts,
        "approved": approved,
        "as_of": money.as_of,
        "used_cr": used,
    }
    if share < 5:
        return Verdict(
            area="money",
            question=q,
            label="As promised",
            level="good",
            reason=f"As promised: {cr(used)} of the {cr(total)} planned has been spent, "
            f"on the uses stated in the prospectus (as of {_month(money.as_of)}).",
        ), info
    label, level = ("Mostly changed", "bad") if share >= 25 else ("Partly changed", "mixed")
    spent = (
        f"{cr(used)} of the {cr(total)} spent so far ({100 * used / total:.0f}%), as of "
        f"{_month(money.as_of)}."
    )
    big = max(cuts, key=lambda x: x[1])[0]
    if (big.revised_cr or 0) < 0.5:
        detail = f", including the entire {cr(big.planned_cr)} {big.short_name} budget"
    else:
        detail = f", mainly from {big.short_name} ({cr(big.planned_cr)} → {cr(big.revised_cr)})"
    ok = " Shareholders approved the change." if approved else ""
    return Verdict(
        area="money",
        question=q,
        label=label,
        level=level,
        reason=f"{label}: {cr(moved)} ({share:.0f}% of the IPO money) was moved to "
        f"different uses{detail}.{ok}",
        supporting=spent,
    ), info


# --- 3. insiders -----------------------------------------------------------------------

_REASON_FRAG = re.compile(
    r"(?i)\b(to (?:fully )?(?:repay|release|fund|pay|meet|secure|optimi[sz]e|increase|"
    r"deleverage)[^.;]{0,90})"
)


def _actor(detail: str | None) -> str:
    names = re.findall(r"\d{4}-\d\d-\d\d ([A-Z][A-Z .&'-]{3,60}?) sold", detail or "")
    if names:
        return f"promoter {names[0].title()}"
    return "the promoter group"


def insider_verdict(svd: SayVsDo | None) -> Verdict:
    q = "Are insiders' actions consistent with their words?"
    if svd is None:
        return Verdict(
            area="insiders",
            question=q,
            label="Not enough data",
            level="na",
            reason="Not enough data: insider filings could not be read.",
        )
    if svd.no_promoter:
        return Verdict(
            area="insiders",
            question=q,
            label="Not applicable",
            level="na",
            reason="Not applicable: the company has no promoter (no founder or parent "
            "in control), so there's no promoter selling or pledging to check.",
        )
    if svd.actions_reviewed == 0 and svd.shareholding_points == 0:
        return Verdict(
            area="insiders",
            question=q,
            label="Not enough data",
            level="na",
            reason="Not enough data: no shareholding or pledge filings could be read "
            "for this company.",
        )
    cs = svd.contradictions
    order = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}
    worst = min(cs, key=lambda c: order[c.severity]) if cs else None
    if worst is None or worst.severity == Severity.LOW:
        dil = any(c.label == "dilution, not selling" for c in cs)
        why = (
            "the promoter's stake fell only because new shares were issued, not because they sold"
            if dil
            else "no promoter selling or pledging close to confident statements on calls"
        )
        return Verdict(
            area="insiders",
            question=q,
            label="Consistent",
            level="good",
            reason=f"Consistent: {why}.",
        )
    label, level = (
        ("Major concerns", "bad") if worst.severity == Severity.HIGH else ("Some concerns", "mixed")
    )
    a = worst.action
    when = _month(a.date)
    if a.action == "promoter_stake_decrease" and a.sold_pct:
        who = _actor(a.detail)
        what = f"{who} sold about {a.sold_pct:.1f}% of the company in the quarter to {when}"
    elif a.action.startswith("pledge"):
        what = f"{_actor(a.detail)} pledged shares (used them as loan collateral) in {when}"
    else:
        what = f"a promoter sale was disclosed in {when}"
    m = _REASON_FRAG.search(a.stated_reason or a.detail or "")
    why = f", saying it was {m[1].strip()}" if m else ", with no reason given"
    days = abs((worst.statement_date - a.date).days)
    return Verdict(
        area="insiders",
        question=q,
        label=label,
        level=level,
        reason=f"{label}: {what}{why}. Management sounded confident on an earnings call "
        + (
            f"{days} days after that quarter ended."
            if a.action == "promoter_stake_decrease" and worst.statement_date >= a.date
            else f"{days} days {'before' if worst.statement_date < a.date else 'after'} it."
        ),
    )


# --- 4. prospectus ---------------------------------------------------------------------


def _plain_flag(flag) -> str:  # noqa: ANN001
    e = flag.evidence or {}
    fid = flag.id
    if fid == "ofs_share":
        return (
            f"{e.get('ofs_share_pct', 0):.0f}% of the IPO was existing shareholders selling "
            "their shares (offer for sale), so that money didn't go to the company"
        )
    if fid == "promoter_drop":
        return (
            f"the promoter's stake fell from {e.get('promoter_pre_pct', 0):.1f}% to "
            f"{e.get('promoter_post_pct', 0):.1f}% through the IPO"
        )
    if fid == "profit_without_cash":
        return "it reported profits while its day-to-day business used up cash"
    if fid == "pre_ipo_jump":
        return "its results jumped sharply in the year just before the IPO"
    if fid == "debt_vs_proceeds":
        return "it carries a lot of debt compared with its own capital"
    if fid == "concentration":
        return (
            f"its top {int(e.get('top_n') or 0)} {e.get('party')} account for "
            f"{e.get('share_pct', 0):.0f}% of the business"
        )
    if fid == "rpt_vs_revenue":
        return (
            f"deals with related parties (people or firms linked to the company) equal "
            f"{e.get('rpt_to_revenue_pct', 0):.0f}% of revenue"
        )
    if fid == "contingent_vs_networth":
        return (
            f"pending lawsuits and claims equal {e.get('exposure_to_net_worth_pct', 0):.0f}% "
            "of its net worth"
        )
    return flag.title.lower()


def prospectus_verdict(scan: ProspectusScan | None, risk: float | None) -> Verdict:
    q = "How risky did the IPO prospectus look?"
    if scan is None or risk is None:
        return Verdict(
            area="prospectus",
            question=q,
            label="Not enough data",
            level="na",
            reason="Not enough data: the prospectus couldn't be read.",
        )
    label, level = (
        ("Low", "good") if risk < 25 else ("Moderate", "mixed") if risk < 50 else ("High", "bad")
    )
    order = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}
    top = sorted(scan.flags, key=lambda f: order[f.severity])[:2]
    why = "; ".join(_plain_flag(f) for f in top) if top else "none of the 8 checks raised a flag"
    return Verdict(
        area="prospectus",
        question=q,
        label=label,
        level=level,
        reason=f"{label}: {why}.",
        supporting=f"Risk score {risk:.0f}/100 = points for each red flag found "
        f"({len(scan.flags)} of {len(scan.checks_run) or 8} checks flagged).",
    )


# --- what it means / what to check -------------------------------------------------------


def what_it_means(vs: dict[str, Verdict], gap: float | None, thumbs: list[str]) -> list[str]:
    out = []
    g = vs["guidance"]
    if g.label == "Unreliable":
        out.append(
            "Management's numbers have often been too optimistic. When they give a new "
            "target, it's sensible to expect less"
            + (f" (their misses averaged {gap:.0f}% short)" if gap else "")
            + "."
        )
    elif g.label == "Mixed":
        out.append(
            "Management hits some targets and misses others, so their forecasts are "
            "useful but not dependable on their own."
        )
    elif g.label == "Reliable":
        out.append(
            "Management has mostly delivered what it said, so its guidance carries more "
            "weight than average."
        )
    out += thumbs[:1]
    m = vs["money"]
    if m.label in ("Mostly changed", "Partly changed"):
        out.append(
            "A large part of the IPO money is being spent differently from the plan "
            "investors were shown. That can be sensible, but the original reasons for "
            "the IPO may no longer apply."
        )
    elif m.label == "As promised":
        out.append("The IPO money has gone where the prospectus said it would.")
    i = vs["insiders"]
    if i.label in ("Major concerns", "Some concerns"):
        out.append(
            "Insiders reduced their stake while sounding confident in public. A stated "
            "reason helps, but watch whether it happens again."
        )
    elif i.label == "Not applicable":
        out.append(
            "There's no promoter, so there's no founder or parent whose selling you can "
            "track; large investors' moves matter more."
        )
    p = vs["prospectus"]
    if p.label == "High":
        out.append(
            "The prospectus showed several warning signs at the IPO; check whether they "
            "have been resolved since."
        )
    return out[:5]


def what_to_check(
    vs: dict[str, Verdict],
    money_info: dict,
    card: PromiseScorecard | None,
    svd: SayVsDo | None,
    scan: ProspectusScan | None,
) -> list[str]:
    out = []
    if money_info.get("cuts") and money_info.get("share_pct", 0) >= 5:
        big = max(money_info["cuts"], key=lambda x: x[1])[0]
        out.append(f"Ask: why was the {big.short_name} money moved, and what pays for it now?")
    if (
        money_info.get("as_of")
        and money_info.get("used_cr", 0) < money_info.get("planned_cr", 0) * 0.99
    ):
        due = money_info["as_of"] + dt.timedelta(days=92 + 45)
        out.append(
            f"Check the next monitoring agency report (the independent agency tracking "
            f"how IPO money is spent), due around {_month(due)}."
        )
    if card:
        pend = [c for c in card.checks if c.status == PromiseStatus.PENDING]
        if pend:
            c = pend[0].promise
            out.append(
                f"Check whether they meet their {c.metric} target of {_fmt(c.target)} by "
                f"{c.deadline} (said on the {c.quarter} call)."
            )
    if vs["guidance"].label == "Not enough history":
        out.append("Their track record on forecasts is too short to judge: note the targets "
                   "they give on the next earnings calls and check them later.")  # fmt: skip
    if vs["guidance"].label in ("Unreliable", "Mixed"):
        out.append(
            "When they announce a new target, compare it with their track record above "
            "before relying on it."
        )
    if vs["insiders"].label in ("Major concerns", "Some concerns"):
        out.append(
            "Check the next quarterly shareholding pattern (who owns the company) for "
            "further promoter selling or pledging."
        )
    if scan:
        for f in scan.flags:
            if f.id == "contingent_vs_networth" and f.citations:
                out.append(
                    f"Read the litigation section of the prospectus (from p."
                    f"{f.citations[0].page}) to see which cases matter most."
                )
                break
    return out[:5]


# --- plain findings ------------------------------------------------------------------------


def plain_findings(
    scan: ProspectusScan | None,
    card: PromiseScorecard | None,
    svd: SayVsDo | None,
    money: IpoMoneyTrail | None,
    money_reason: str | None,
) -> list[PlainFinding]:
    out: list[PlainFinding] = []
    if money_reason and money:
        out.append(
            PlainFinding(
                area="money",
                severity=Severity.HIGH if "Mostly" in money_reason else Severity.MEDIUM,
                what=money_reason.split(": ", 1)[-1],
                why="The IPO was sold on these uses; changing them changes the "
                "story investors bought into.",
                citations=money.plan_change_citations[:1],
            )
        )
    if card:
        for c in card.checks:
            if c.status != PromiseStatus.MISSED:
                continue
            p = c.promise
            short = f" ({c.shortfall_pct:.0f}% short)" if c.shortfall_pct else ""
            out.append(
                PlainFinding(
                    area="guidance",
                    severity=Severity.MEDIUM,
                    what=f"Missed: said {p.metric} of {_fmt(p.target)} by "
                    f"{p.deadline}; got {c.actual}{short}.",
                    why="A missed target shows how far to trust the next one.",
                    citations=c.citations[:2],
                )
            )
    if svd:
        for c in svd.contradictions:
            if c.severity == Severity.LOW:
                continue
            v = insider_verdict(SayVsDo(contradictions=[c], actions_reviewed=1))
            out.append(
                PlainFinding(
                    area="insiders",
                    severity=c.severity,
                    what=v.reason.split(": ", 1)[-1],
                    why="Insiders selling or borrowing against shares while "
                    "sounding upbeat is worth a closer look.",
                    citations=[c.statement_citation, c.action.citation, *c.action.evidence][:3],
                )
            )
    if scan:
        for f in scan.flags:
            if f.severity == Severity.LOW:
                continue
            out.append(
                PlainFinding(
                    area="prospectus",
                    severity=f.severity,
                    what=_plain_flag(f)[0].upper() + _plain_flag(f)[1:] + ".",
                    why=_WHY.get(f.id, "Worth checking in the prospectus."),
                    citations=f.citations[:2],
                )
            )
    order = {"money": 0, "guidance": 1, "insiders": 2, "prospectus": 3}
    sev = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}
    return sorted(out, key=lambda f: (order[f.area], sev[f.severity]))


def _fmt(target: str | None) -> str:
    if not target:
        return "?"
    m = re.fullmatch(r"([\d.]+) (crore|units|gwh)", target)
    if m:
        v = float(m[1])
        return {"crore": f"₹{v:,.0f} cr", "units": f"{v:,.0f} units", "gwh": f"{v:g} GWh"}[m[2]]
    return target


_WHY = {
    "ofs_share": "Money from an offer for sale goes to the sellers, not the business.",
    "promoter_drop": "A founder or parent cutting their stake can signal less commitment.",
    "profit_without_cash": "Profits that don't turn into cash can be fragile.",
    "pre_ipo_jump": "A sudden jump just before listing may not last.",
    "debt_vs_proceeds": "Heavy debt makes a business more fragile in bad years.",
    "concentration": "Losing one big customer or supplier would hurt.",
    "rpt_vs_revenue": "Deals with insiders can move money out of the company.",
    "contingent_vs_networth": "If the cases go badly, they could cost a lot relative to the "
    "company's capital.",
}
