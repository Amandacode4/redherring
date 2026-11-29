"""Say vs do: bullish concall talk near promoter stake reductions or pledges.

Inputs are all public and deterministic:
- Statements: management sentences in concalls with confidence language (lexicon below).
- Actions: (1) falls in promoter + promoter-group holding between consecutive quarterly
  shareholding filings, (2) exchange announcements of pledge creation / invocation and
  SAST disclosures that mention a sale or disposal.

A stake fall can be dilution (QIP, ESOP allotment), not selling. When an allotment was
announced in the same window we say so. A pledge is not a sale, but it is a sign the
promoter is borrowing against their shares.
"""

from __future__ import annotations

import datetime as dt
import re

from pydantic import BaseModel

from redherring.analysis.promises import cite, sentences
from redherring.models import (
    Citation,
    Contradiction,
    DocType,
    Document,
    InsiderAction,
    Severity,
)
from redherring.parsing.transcript import Transcript

BULLISH = re.compile(
    r"(?i)\b(confident|very (?:strong|positive|bullish|optimistic)|bullish|optimistic|"
    r"robust|record (?:high|quarter|year|sales|revenue)|best[- ]ever|on track|strong demand|"
    r"exciting|tremendous|huge opportunity|accelerat\w+|momentum|outperform\w*|"
    r"(?:we are|we're) (?:very )?(?:well )?positioned|significant(?:ly)? (?:grow|growth|scale)|"
    r"turn(?:ed)? the corner|inflection|profitab\w+ (?:soon|shortly|this year|next quarter))\b"
)
_DISCLAIMER = re.compile(
    r"(?i)forward[-\s]*looking|safe[-\s]*harbo|cautious|\b(would|means|if)\b"
)  # hedged or hypothetical != confident
WINDOW_DAYS = 90


class ShareholdingPoint(BaseModel):
    date: dt.date
    promoter_pct: float
    url: str | None = None
    promoter_shares: int | None = None
    total_shares: int | None = None


def bullish_statements(t: Transcript, min_hits: int = 1) -> list[tuple[str, int]]:
    """(sentence, page) of management statements with confidence language."""
    out = []
    for turn in t.turns:
        if turn.role != "management":
            continue
        for s in sentences(turn.text):
            if (
                40 <= len(s) <= 350
                and not _DISCLAIMER.search(s)
                and len(BULLISH.findall(s)) >= min_hits
            ):
                out.append((s, turn.page))
    return out


def stake_actions(points: list[ShareholdingPoint], symbol: str) -> list[InsiderAction]:
    """Falls in promoter-group holding between consecutive filings, split into the part
    explained by dilution (same promoter shares, more shares outstanding) and the part
    from promoter shares actually going down (sold or transferred)."""
    pts = sorted(points, key=lambda p: p.date)
    out = []
    for prev, cur in zip(pts, pts[1:], strict=False):
        drop = round(prev.promoter_pct - cur.promoter_pct, 2)
        if drop < 0.1:
            continue
        sold = dil = None
        detail = None
        if prev.promoter_shares and cur.promoter_shares and cur.total_shares:
            fewer = max(0, prev.promoter_shares - cur.promoter_shares)
            sold = round(100 * fewer / cur.total_shares, 2)
            dil = round(max(0.0, drop - sold), 2)
            shares = f"promoter-group shares {prev.promoter_shares:,} → {cur.promoter_shares:,}"
            if sold < 0.05:
                detail = (
                    f"All of it is dilution: {shares} (not fewer) while total shares rose "
                    f"to {cur.total_shares:,}."
                )
            elif dil < 0.05:
                detail = (
                    f"None of it is dilution: {shares}, i.e. {sold:.2f} pp of the company "
                    "sold or transferred by the promoter group."
                )
            else:
                detail = (
                    f"{dil:.2f} pp of the {drop:.2f} pp fall is dilution from new shares and "
                    f"{sold:.2f} pp is fewer promoter shares ({shares})."
                )
        out.append(
            InsiderAction(
                action="promoter_stake_decrease",
                actor="Promoter & promoter group",
                date=cur.date,
                pct_of_equity=drop,
                sold_pct=sold,
                dilution_pct=dil,
                shares=float(prev.promoter_shares - cur.promoter_shares)
                if prev.promoter_shares
                and cur.promoter_shares
                and prev.promoter_shares > cur.promoter_shares
                else None,
                since=prev.date,
                detail=detail,
                citation=Citation(
                    source_doc=f"{symbol} shareholding pattern as of {cur.date} "
                    f"(promoter {prev.promoter_pct}% → {cur.promoter_pct}%)",
                    doc_type=DocType.SHAREHOLDING_PATTERN,
                    url=cur.url,
                ),
            )
        )
    return out


_PLEDGE_CREATE = re.compile(r"(?i)creation of pledge|pledge of shares|invocation|encumbrance")
_SALE = re.compile(r"(?i)\b(sale|sold|disposal|dispos\w+|offload\w*)\b")
_BENIGN_PLEDGE = re.compile(
    r"(?i)\b(rights issue|subscription|to participate|no shares are being sold|"
    r"to secure[^.]{0,120}\b(debentures|loan|borrowing|facility)|non-disposal undertaking)\b"
)


def severity_for(action: InsiderAction) -> tuple[Severity, str]:
    """Severity rules for say-vs-do findings (documented in CLAUDE.md, tested):

    - pledge invoked by the lender: HIGH ('pledge invoked')
    - pledge whose filing states its purpose (rights-issue subscription, securing a
      group company's borrowing): LOW ('explained by filing'); otherwise MEDIUM
    - promoter sale whose company disclosure states a specific purpose (repay a loan or
      debt, release pledges, pay tax): MEDIUM ('shares sold, reason stated')
    - promoter stake fall with share counts known: unexplained (sold) part >= 2 pp HIGH,
      >= 0.25 pp MEDIUM, else LOW; fully explained by dilution: LOW ('dilution, not selling')
    - stake fall without share counts: MEDIUM ('selling or dilution: unknown')
    - sale disclosure: MEDIUM ('shares sold')
    """
    if action.action == "pledge_invocation":
        return Severity.HIGH, "pledge invoked"
    if action.action == "pledge":
        if action.detail and _BENIGN_PLEDGE.search(action.detail):
            return Severity.LOW, "explained by filing"
        return Severity.MEDIUM, "pledge, purpose not stated"
    if action.action == "promoter_stake_decrease":
        if action.sold_pct is None:
            return Severity.MEDIUM, "selling or dilution: unknown"
        if action.sold_pct < 0.05:
            return Severity.LOW, "dilution, not selling"
        if action.stated_reason and _SPECIFIC_REASON.search(action.stated_reason):
            # still a sale; a specific stated purpose (repaying a loan, releasing pledges)
            # caps it at MEDIUM
            return Severity.MEDIUM, "shares sold, reason stated"
        if action.sold_pct >= 2:
            return Severity.HIGH, "shares sold"
        return (Severity.MEDIUM if action.sold_pct >= 0.25 else Severity.LOW), "shares sold"
    return Severity.MEDIUM, "shares sold"


_SPECIFIC_REASON = re.compile(r"(?i)\b(repay\w*|loan|debt|deleverag\w*|pledge\w*|tax\w*)\b")
_GENERAL_REASON = re.compile(
    r"(?i)\b(aimed at|in order to|purpose|allocated to|to increase|free float|liquidity|"
    r"solely)\b"
)
_SALE_CONTEXT = re.compile(
    r"(?i)\b(monetis\w*|monetiz\w*|sale|sold|sell\w*|divest\w*|stake|placement|proceeds|"
    r"offering|bookbuilding)\b"
)
_BOILERPLATE = re.compile(r"(?i)jurisdiction|securities act|not for (?:publication|distribution)")
_SALE_STATEMENT = re.compile(
    r"(?i)company statement|monetis|stake sale|sale of (?:equity )?shares|bulk deal|block deal|"
    r"regulation 29|reg\.? ?29|substantial acquisition|disposal of shares|"
    r"press release by [^:]{0,60}promoter"
)


def is_sale_statement(title: str) -> bool:
    """Announcements that may explain a promoter sale (company statements, Reg 29, deals)."""
    return bool(_SALE_STATEMENT.search(title))


def sale_reason(text: str) -> str | None:
    """The filing's own words on why promoter shares were sold, quoted verbatim: the first
    sentence about the sale that gives a specific purpose (repay a loan, release pledges,
    deleverage, pay tax), else one that gives a general aim (free float, liquidity)."""
    flat = re.sub(r"\s+", " ", text)
    if "Company Statement:" in flat:
        flat = flat[flat.index("Company Statement:") + len("Company Statement:") :]
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(])", flat)]
    sents = [x for x in sents if _SALE_CONTEXT.search(x) and not _BOILERPLATE.search(x)]
    # a specific purpose (repay a loan, release pledges, deleverage) first, else a general aim
    for rx in (_SPECIFIC_REASON, _GENERAL_REASON):
        for sent in sents:
            if rx.search(sent):
                return sent if len(sent) <= 320 else sent[:317] + "…"
    return None


def _kind(doc: Document) -> str:
    return "promoter press release" if "press release" in doc.title.lower() else "company statement"


def attach_sale_evidence(
    action: InsiderAction,
    deals: list[dict],
    statements: list[tuple[Document, str]],
) -> None:
    """Add the bulk/block deals in the period and the company's stated reason to a stake
    fall that involved fewer promoter shares (a sale or transfer)."""
    sells = [d for d in deals if d["side"] == "SELL"]
    if sells:
        total = sum(d["qty"] for d in sells)
        rows = "; ".join(
            f"{d['date']} {d['client']} sold {d['qty']:,} at ₹{d['price']:,.2f} ({d['kind']})"
            for d in sells
        )
        match = ""
        if action.shares:
            match = (
                " (equals the fall in promoter-group shares)"
                if abs(total - action.shares) <= 0.001 * action.shares
                else f" (promoter-group shares fell by {action.shares:,.0f})"
            )
        action.detail = (action.detail or "") + f" NSE deals: {rows}; total {total:,}{match}."
        action.evidence.append(
            Citation(
                source_doc=f"NSE bulk/block deals, {sells[0]['date']} to {sells[-1]['date']}",
                doc_type=DocType.INSIDER_DISCLOSURE,
                url=sells[0].get("url"),
            )
        )
    for doc, text in sorted(statements, key=lambda x: x[0].date or dt.date.max):
        reason = sale_reason(text)
        if reason:
            action.stated_reason = reason
            action.detail = (action.detail or "") + (
                f' Stated reason ({_kind(doc)}, {doc.date}): "{reason}"'
            )
            action.evidence.append(
                Citation(
                    source_doc=f"Company statement filed {doc.date}",
                    doc_type=DocType.INSIDER_DISCLOSURE,
                    url=doc.url,
                )  # fmt: skip
            )
            break


_PLEDGE_WORDS = re.compile(r"(?i)\b(pledg\w*|encumbrance|non-disposal undertaking|NDU)\b")
_PURPOSE_WORDS = re.compile(
    r"(?i)\b(to fund|to secure|solely|purpose|in order to|to participate|"
    r"no shares are being sold)\b"
)


def pledge_purpose(text: str) -> str | None:
    """The filing's own words on why shares were pledged, quoted verbatim (excerpted
    around the purpose phrase when the legal sentence is long)."""
    flat = re.sub(r"\s+", " ", text)
    quotes = []
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(])", flat):
        if not _PLEDGE_WORDS.search(sent):
            continue
        m = _PURPOSE_WORDS.search(sent)
        if not m:
            continue
        lo = max(0, m.start() - 140)
        excerpt = sent[lo:].strip()
        if "“" in excerpt[: m.start() - lo]:  # start at the quoted company statement
            excerpt = excerpt[excerpt.index("“") :]
        elif lo:
            excerpt = "…" + excerpt
        quotes.append(excerpt if len(excerpt) <= 320 else excerpt[:317] + "…")
    if not quotes:
        return None
    return " ".join(dict.fromkeys(quotes[:2]))


def announcement_actions(
    docs: list[Document], texts: dict[str, str] | None = None
) -> list[InsiderAction]:
    """Pledge and sale disclosures. `texts` maps a filing URL to its text, used to quote
    the stated purpose of a pledge."""
    out = []
    for d in docs:
        if d.date is None:
            continue
        if (
            d.doc_type == DocType.PLEDGE_DISCLOSURE
            and _PLEDGE_CREATE.search(d.title)
            and not re.search(r"(?i)release|revoc", d.title)
        ):  # noqa: E501
            action = "pledge_invocation" if "invocation" in d.title.lower() else "pledge"
        elif d.doc_type == DocType.INSIDER_DISCLOSURE and _SALE.search(d.title):
            action = "sell"
        else:
            continue
        detail = pledge_purpose((texts or {}).get(d.url or "", "")) if action != "sell" else None
        out.append(
            InsiderAction(
                action=action,
                actor="Promoter (per exchange filing)",
                date=d.date,
                detail=detail,
                citation=Citation(source_doc=d.title, doc_type=d.doc_type, url=d.url),
            )
        )
    return out


def find_contradictions(
    company_name: str,
    transcripts: list[Transcript],
    actions: list[InsiderAction],
    allotments: list[Document],
    window: int = WINDOW_DAYS,
) -> list[Contradiction]:
    out = []
    for t in transcripts:
        if not t.call_date:
            continue
        stmts = bullish_statements(t)
        if not stmts:
            continue
        # The most emphatic statement of the call.
        stmt, page = max(stmts, key=lambda sp: len(BULLISH.findall(sp[0])))
        for a in actions:
            days = (a.date - t.call_date).days
            # Shareholding points are period ends: the fall happened sometime in the 3
            # months before, so match if the call falls within that quarter or the window.
            lo = -window if a.action != "promoter_stake_decrease" else -window
            if not (lo <= days <= window):
                continue
            if a.action == "promoter_stake_decrease":
                start = a.date - dt.timedelta(days=95)
                dil = [d for d in allotments if d.date and start <= d.date <= a.date]
                what = (
                    f"promoter holding fell {a.pct_of_equity:.2f} percentage points in the "
                    f"quarter to {a.date}"
                )
                if a.detail:  # share counts known: say exactly how much was dilution
                    caveat = " " + a.detail
                elif dil:
                    caveat = (
                        " An allotment of shares was announced in the same quarter, so "
                        "part or all of this may be dilution rather than selling."
                    )
                else:
                    caveat = " Could be selling or dilution; check the SAST and allotment filings."
            elif a.action.startswith("pledge"):
                what, caveat = (
                    f"a promoter pledge was disclosed on {a.date}",
                    (
                        (
                            f" The filing states: {a.detail}"
                            if a.detail.startswith("“")
                            else f' The filing states: "{a.detail}"'
                        )
                        if a.detail
                        else " A pledge is borrowing against shares, not a sale; the filing "
                        "doesn't state a purpose."
                    ),
                )
            else:
                what, caveat = f"a promoter sale was disclosed on {a.date}", ""
            when = "after" if days >= 0 else "before"
            sev, label = severity_for(a)
            out.append(
                Contradiction(
                    severity=sev,
                    label=label,
                    statement=stmt,
                    statement_date=t.call_date,
                    statement_citation=cite(company_name, t, page),
                    action=a,
                    days_apart=days,
                    explanation=f"[{label}] On the {t.quarter} call ({t.call_date}) management "
                    f"sounded confident; {abs(days)} days {when} that, {what}.{caveat}",
                )
            )
    # one row per action: the closest call
    best: dict[tuple[str, dt.date], Contradiction] = {}
    for c in out:
        k = (c.action.action, c.action.date)
        if k not in best or abs(c.days_apart) < abs(best[k].days_apart):
            best[k] = c
    return sorted(best.values(), key=lambda c: c.action.date)
