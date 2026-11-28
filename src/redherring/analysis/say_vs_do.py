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
from redherring.models import Citation, Contradiction, DocType, Document, InsiderAction
from redherring.parsing.transcript import Transcript

BULLISH = re.compile(
    r"(?i)\b(confident|very (?:strong|positive|bullish|optimistic)|bullish|optimistic|"
    r"robust|record (?:high|quarter|year|sales|revenue)|best[- ]ever|on track|strong demand|"
    r"exciting|tremendous|huge opportunity|accelerat\w+|momentum|outperform\w*|"
    r"(?:we are|we're) (?:very )?(?:well )?positioned|significant(?:ly)? (?:grow|growth|scale)|"
    r"turn(?:ed)? the corner|inflection|profitab\w+ (?:soon|shortly|this year|next quarter))\b"
)
_DISCLAIMER = re.compile(r"(?i)forward[- ]looking|safe harbo|cautious")  # hedged != bullish
WINDOW_DAYS = 90


class ShareholdingPoint(BaseModel):
    date: dt.date
    promoter_pct: float
    url: str | None = None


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
    pts = sorted(points, key=lambda p: p.date)
    out = []
    for prev, cur in zip(pts, pts[1:], strict=False):
        drop = round(prev.promoter_pct - cur.promoter_pct, 2)
        if drop >= 0.1:
            out.append(
                InsiderAction(
                    action="promoter_stake_decrease",
                    actor="Promoter & promoter group",
                    date=cur.date,
                    pct_of_equity=drop,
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


def announcement_actions(docs: list[Document]) -> list[InsiderAction]:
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
        out.append(
            InsiderAction(
                action=action,
                actor="Promoter (per exchange filing)",
                date=d.date,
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
                caveat = (
                    " An allotment of shares was announced in the same quarter, so part "
                    "or all of this may be dilution rather than selling."
                    if dil
                    else " Could be selling or dilution; check the SAST and allotment filings."
                )
            elif a.action.startswith("pledge"):
                what, caveat = (
                    f"a promoter pledge was disclosed on {a.date}",
                    (
                        " A pledge is borrowing against shares, not a sale, but signals the "
                        "promoter needs liquidity."
                    ),
                )
            else:
                what, caveat = f"a promoter sale was disclosed on {a.date}", ""
            when = "after" if days >= 0 else "before"
            out.append(
                Contradiction(
                    statement=stmt,
                    statement_date=t.call_date,
                    statement_citation=cite(company_name, t, page),
                    action=a,
                    days_apart=days,
                    explanation=f"On the {t.quarter} call ({t.call_date}) management sounded "
                    f"confident; {abs(days)} days {when} that, {what}.{caveat}",
                )
            )
    # one row per action: the closest call
    best: dict[tuple[str, dt.date], Contradiction] = {}
    for c in out:
        k = (c.action.action, c.action.date)
        if k not in best or abs(c.days_apart) < abs(best[k].days_apart):
            best[k] = c
    return sorted(best.values(), key=lambda c: c.action.date)
