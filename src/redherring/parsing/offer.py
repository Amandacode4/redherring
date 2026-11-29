"""Parse the standard blocks of an offer document (DRHP/RHP/prospectus).

Most of what the red-flag checks need is in the "Offer Document Summary" that SEBI ICDR
(Schedule VI, Part A) requires at the front of every offer document: objects of the
offer, pre/post-offer promoter shareholding, contingent liabilities, outstanding
litigation and related party transactions. Each parser returns None when it can't read
its block, so the check can be reported as skipped instead of guessed.

All amounts are converted to ₹ crore.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from redherring.parsing.pdf import ParsedPdf, Section
from redherring.parsing.tables import TO_CRORE, find_rows, page_lines, resolve_periods

_WS = re.compile(r"\s+")
_UNIT_RX = re.compile(r"(?i)(?:₹|rs\.?|inr)\s*(?:in\s*)?(million|mn|lakhs?|lacs?|crores?)")
_AMT = r"(\d[\d,]*(?:\.\d+)?)"


def _unit(text: str, default: float | None = None) -> float | None:
    m = _UNIT_RX.search(text)
    return TO_CRORE.get(m[1].lower().rstrip("s")) if m else default


def _num(s: str) -> float:
    return float(s.replace(",", ""))


class Cited(BaseModel):
    page: int
    page_label: str | None = None


# --- generic block finder --------------------------------------------------------------


class Block(BaseModel):
    start_page: int
    lines: list[tuple[int, str]]  # (page, line)

    @property
    def text(self) -> str:
        return "\n".join(t for _, t in self.lines)


def find_block(
    pdf: ParsedPdf,
    start_rx: str,
    end_rx: str,
    pages: range | list[int] | None = None,
    max_lines: int = 160,
) -> Block | None:
    """Lines from the first line matching start_rx up to (not including) end_rx."""
    start = re.compile(start_rx, re.I)
    end = re.compile(end_rx, re.I)
    pages = pages or range(1, pdf.page_count + 1)
    collecting: list[tuple[int, str]] | None = None
    first = 0
    for p in pages:
        for ln in pdf.page(p).lines:
            if collecting is None:
                if start.search(ln):
                    collecting, first = [(p, ln)], p
                continue
            if end.search(ln) or len(collecting) >= max_lines:
                return Block(start_page=first, lines=collecting)
            collecting.append((p, ln))
    return Block(start_page=first, lines=collecting) if collecting else None


def summary_pages(pdf: ParsedPdf, sections: dict[str, Section]) -> range:
    rf = sections.get("risk_factors")
    return range(1, (rf.start_page if rf else min(60, pdf.page_count)))


# --- offer structure -------------------------------------------------------------------


class OfferStructure(Cited):
    fresh_issue_cr: float | None = None
    ofs_cr: float | None = None
    fresh_shares: int | None = None
    ofs_shares: int | None = None
    notes: list[str] = Field(default_factory=list)

    @property
    def total_cr(self) -> float | None:
        if self.fresh_issue_cr is None or self.ofs_cr is None:
            return None
        return self.fresh_issue_cr + self.ofs_cr


_OFFER_PART = re.compile(
    r"(?i)(?:up to\s+)?(\d[\d,]*)\s*[*^#]*\s*equity\s+shares.{0,120}?aggregating\s+(?:up\s+)?to\s*"
    r"₹\s*(\[●\]|" + _AMT + r")\s*[*^#]*\s*(million|crore|lakhs?)?"
)


def offer_structure(pdf: ParsedPdf, sections: dict[str, Section]) -> OfferStructure | None:
    sec = sections.get("the_offer")
    if not sec:
        return None
    pages = range(sec.start_page, min(sec.end_page, sec.start_page + 2) + 1)
    out: OfferStructure | None = None
    for p in pages:
        lines = pdf.page(p).lines
        for i, ln in enumerate(lines):
            kind = None
            if re.match(r"(?i)^fresh issue\b", ln):
                kind = "fresh"
            elif re.match(r"(?i)^offer for sale\b", ln):
                kind = "ofs"
            if not kind:
                continue
            window = _WS.sub(" ", " ".join(lines[i : i + 4]))
            m = _OFFER_PART.search(window)
            if not m:
                continue
            out = out or OfferStructure(page=p, page_label=pdf.page(p).label)
            shares = int(m[1].replace(",", ""))
            amount = None
            if m[2] != "[●]":
                amount = _num(m[3]) * TO_CRORE.get((m[4] or "million").lower().rstrip("s"), 0.1)
            if kind == "fresh" and out.fresh_shares is None:
                out.fresh_shares, out.fresh_issue_cr = shares, amount
            elif kind == "ofs" and out.ofs_shares is None:
                out.ofs_shares, out.ofs_cr = shares, amount
        if out and out.fresh_shares is not None and out.ofs_shares is not None:
            break
    if out and out.ofs_shares is not None and out.fresh_shares is None:
        text = " ".join(pdf.page(p).text for p in pages)
        if not re.search(r"(?i)\bfresh issue\b", text):
            out.fresh_issue_cr, out.fresh_shares = 0.0, 0
            out.notes.append("No fresh issue in the offer: the entire issue is an offer for sale.")
    if out and (out.fresh_issue_cr is None or out.ofs_cr is None):
        out.notes.append("Offer amounts not stated (price not fixed in this document).")
    return out


# --- promoter holding -----------------------------------------------------------------


class PromoterHolding(Cited):
    pre_pct: float
    post_pct: float | None = None
    rows: int = 0


_HOLD_ROW = re.compile(
    r"(\d[\d,]{3,})\s*[#*^]*\s+(\d{1,3}\.\d{1,2}|Negligible)"
    r"(?:\s+(\d[\d,]{3,}|-)\s*[#*^]*\s+(\d{1,3}\.\d{1,2}|Negligible|-))?\s*$",
    re.I,
)


_NO_PROMOTER = re.compile(
    r"(?i)(?:does not have|has no|there is no|without)\s+(?:an?\s+)?identifiable\s+promoters?"
)


def has_no_promoter(pdf: ParsedPdf) -> bool:
    """The offer document says the company has no identifiable promoter (Swiggy, Zomato,
    Paytm, Policybazaar, Delhivery...); usually on the cover page."""
    return bool(_NO_PROMOTER.search(_WS.sub(" ", pdf.text_range(1, min(30, pdf.page_count)))))


def selling_holders(pdf: ParsedPdf, sections: dict[str, Section]) -> PromoterHolding | None:
    """Combined pre/post stake of the selling shareholders (for companies with no promoter,
    these are the existing investors), from the same summary table."""
    return promoter_holding(pdf, sections, kind="selling")


def promoter_holding(
    pdf: ParsedPdf, sections: dict[str, Section], kind: str = "promoter"
) -> PromoterHolding | None:
    blk = find_block(
        pdf,
        r"^(aggregate )?pre-offer (and post[- ]+offer )?shareholding of",
        r"^(summary of|for further details|\*\s*taking into account|the aggregate pre-offer "
        r"and post-offer shareholding of the selling)",
        pages=summary_pages(pdf, sections),
    )
    if not blk:
        return None
    title = " ".join(ln for _, ln in blk.lines[:3]).lower()
    mentions_promoter = any(re.match(r"(?i)^promoters?\b", ln.strip()) for _, ln in blk.lines)
    if (
        kind == "promoter"
        and "selling shareholder" in title
        and "promoter" not in title
        and not mentions_promoter
    ):
        # a table of the selling shareholders with no promoter category: these are
        # investors, never promoters (e.g. Swiggy's Accel / Elevation / Coatue rows)
        return None
    scope: str | None = None  # "in" (promoter / group), "out" (others), None (no headers)
    saw_out = False
    saw_header = False
    pre = post = 0.0
    post_seen = False
    rows = 0
    total: tuple[float, float | None] | None = None
    for _, ln in blk.lines:
        s = ln.strip()
        if re.match(
            r"(?i)^promoters?\b(?!.{0,15}selling shareholders? \d)", s
        ) and not _HOLD_ROW.search(s):
            scope, saw_header = "in", True
            continue
        if re.match(
            r"(?i)^(investor|other|public|selling shareholders|shareholders other|non-promoter)", s
        ) and not _HOLD_ROW.search(s):
            scope, saw_header = "out", True
            saw_out = True
            continue
        m = _HOLD_ROW.search(s)
        if not m:
            continue
        pct = lambda v: 0.0 if v is None or v.lower() in {"negligible", "-"} else float(v)  # noqa: E731
        if re.match(r"(?i)^total\b", s):
            if re.match(r"(?i)^total\s*\(", s):
                continue  # sub-total like "Total (A)"; rows already counted
            total = (pct(m[2]), pct(m[4]) if m[4] else None)
            continue
        if saw_header and scope != "in":
            continue
        rows += 1
        pre += pct(m[2])
        if m[4]:
            post += pct(m[4])
            post_seen = True
    page = blk.start_page
    # Quote the document's own Total when it covers exactly the promoter rows (no other
    # shareholders in the table): summing rounded rows drifts (99.99 vs the stated 100.00).
    if total and saw_header and not saw_out:
        saw_header = False
    if not saw_header:
        if not total:
            return None
        return PromoterHolding(
            page=page,
            page_label=pdf.page(page).label,
            pre_pct=total[0],
            post_pct=total[1],
            rows=rows,
        )
    if rows == 0:
        return None
    return PromoterHolding(
        page=page,
        page_label=pdf.page(page).label,
        pre_pct=round(pre, 2),
        post_pct=round(post, 2) if post_seen else None,
        rows=rows,
    )


# --- objects of the issue -------------------------------------------------------------


class ObjectItem(BaseModel):
    name: str
    amount_cr: float


class ObjectsOfIssue(Cited):
    items: list[ObjectItem]
    net_proceeds_cr: float | None = None

    @property
    def debt_repayment_cr(self) -> float:
        rx = re.compile(r"(?i)repay|prepay|indebtedness|borrowing|\bloans?\b")
        return sum(i.amount_cr for i in self.items if rx.search(i.name))


_OBJ_ROW = re.compile(r"^(.*?\S)\s{2,}" + _AMT + r"\s*[#*^]*\s*$")


def objects_of_issue(pdf: ParsedPdf, sections: dict[str, Section]) -> ObjectsOfIssue | None:
    blk = find_block(
        pdf,
        r"^objects of the (offer|issue)\s*$",
        r"^(for further details|aggregate pre-offer|pre-offer shareholding|summary of)",
        pages=summary_pages(pdf, sections),
    )
    if not blk:
        return None
    unit = _unit(blk.text, default=None)
    items: list[ObjectItem] = []
    net = None
    for _, ln in blk.lines:
        m = _OBJ_ROW.match(ln.strip())
        if not m or unit is None:
            continue
        name, amt = _WS.sub(" ", m[1]).strip(" *^#"), _num(m[2]) * unit
        if re.search(r"(?i)net proceeds|^total", name):
            net = amt
        else:
            items.append(ObjectItem(name=name, amount_cr=round(amt, 4)))
    if not items:
        return None
    items = drop_split_parents(items)
    p = blk.start_page
    return ObjectsOfIssue(page=p, page_label=pdf.page(p).label, items=items, net_proceeds_cr=net)


_SUB_ITEM = re.compile(r"^\s*\(?[a-h]\)\s")


def drop_split_parents(items: list[ObjectItem]) -> list[ObjectItem]:
    """An object followed by sub-items "(a) …", "(b) …" whose amounts add up to it is listed
    twice (Swiggy: "2. Investment in Scootsy for (a) dark stores; (b) lease payments" then
    (a) and (b)). Monitoring reports list the sub-items, so keep those and drop the parent;
    otherwise every later object is matched to the wrong row."""
    out: list[ObjectItem] = []
    i = 0
    while i < len(items):
        j = i + 1
        while j < len(items) and _SUB_ITEM.match(items[j].name):
            j += 1
        subs = items[i + 1 : j]
        if subs and abs(sum(x.amount_cr for x in subs) - items[i].amount_cr) <= max(
            0.5, 0.005 * items[i].amount_cr
        ):
            out.extend(subs)
        else:
            out.extend(items[i:j])
        i = j
    return out


# --- contingent liabilities -----------------------------------------------------------


class ContingentLiabilities(Cited):
    total_cr: float


def contingent_liabilities(
    pdf: ParsedPdf, sections: dict[str, Section]
) -> ContingentLiabilities | None:
    blk = find_block(
        pdf,
        r"^summary of contingent liabilities",
        r"^(for further details|summary of|for details)",
        pages=summary_pages(pdf, sections),
    )
    if not blk:
        return None
    p = blk.start_page
    if re.search(r"(?i)\bno contingent liabilities\b", blk.text):
        return ContingentLiabilities(page=p, page_label=pdf.page(p).label, total_cr=0.0)
    unit = _unit(blk.text)
    if unit is None:
        return None
    total, summed = None, 0.0
    for _, ln in blk.lines:
        m = re.match(r"^(.*?[A-Za-z)\]])(?:\(\d\))?\s{2,}(\(?" + _AMT + r"\)?|-)(\s|$)", ln.strip())
        if not m:
            continue
        val = 0.0 if m[2] == "-" else _num(m[3])
        if re.match(r"(?i)^total\b", m[1]):
            total = val
        else:
            summed += val
    amount = total if total is not None else summed
    return ContingentLiabilities(
        page=p, page_label=pdf.page(p).label, total_cr=round(amount * unit, 4)
    )


# --- litigation -----------------------------------------------------------------------


class LitigationSummary(Cited):
    cases: int
    amount_cr: float


_LIT_TOK = re.compile(r"^(nil|na|n\.a\.|-|\d[\d,]*(?:\.\d+)?)[*#^@$†‡]*$", re.I)


def litigation_summary(pdf: ParsedPdf, sections: dict[str, Section]) -> LitigationSummary | None:
    blk = find_block(
        pdf,
        r"^summary of outstanding litigation",
        r"^(\*|for further details|risk factors$|summary of contingent|there are no group)",
        pages=summary_pages(pdf, sections),
    )
    if not blk:
        return None
    unit = _unit(blk.text, default=0.1)  # these tables are almost always ₹ million
    cases, amount, rows = 0, 0.0, 0
    for _, ln in blk.lines:
        toks = ln.split()
        run = []
        for t in reversed(toks):
            if _LIT_TOK.match(t):
                run.append(t)
            else:
                break
        if len(run) < 4:
            continue
        run.reverse()
        rows += 1
        *counts, amt = run
        for c in counts:
            c = c.rstrip("*#^@$†‡").replace(",", "")
            if re.fullmatch(r"\d+", c):
                cases += int(c)
        if re.match(r"\d", amt):
            amount += _num(amt.rstrip("*#^@$†‡"))
    if rows == 0:
        return None
    p = blk.start_page
    return LitigationSummary(
        page=p, page_label=pdf.page(p).label, cases=cases, amount_cr=round(amount * unit, 4)
    )


# --- related party transactions -------------------------------------------------------


class RelatedPartySummary(Cited):
    fiscal: str
    transactions_cr: float = Field(
        description="Related-party transactions in the latest full fiscal year (₹ crore)"
    )
    balances_cr: float = Field(default=0.0, description="Period-end outstanding balances")
    basis: str = Field(
        description="'stated total' (the table's own Total row) or 'sum of rows' (an estimate)"
    )
    rows: int

    @property
    def gross_cr(self) -> float:  # kept for older callers
        return self.transactions_cr + self.balances_cr


def related_party_summary(
    pdf: ParsedPdf, sections: dict[str, Section], path: str
) -> RelatedPartySummary | None:
    blk = find_block(
        pdf,
        r"^summary of related party transactions",
        r"^(notes?:|for (further )?details|details of (all )?financing|issuance of equity|"
        r"weighted average|cost of acquisition|average cost)",
        pages=summary_pages(pdf, sections),
        max_lines=600,
    )
    if not blk:
        return None
    pages = sorted({p for p, _ in blk.lines})
    first_key = _WS.sub(" ", blk.lines[0][1]).strip()[:30]
    last_key = _WS.sub(" ", blk.lines[-1][1]).strip()[:30]

    def _index(page: int, key: str, default: int) -> int:
        texts = [_WS.sub(" ", ln.text) for ln in page_lines(path, page)]
        return next((i for i, t in enumerate(texts) if key in t), default)

    lo = _index(pages[0], first_key, 0)
    hi = _index(pages[-1], last_key, 10**6)
    rows = [
        r
        for r in find_rows(path, pages, re.compile(r"."), indent_tol=10_000)
        if not (r.page == pages[0] and r.line_index < lo)
        and not (r.page == pages[-1] and r.line_index > hi)
    ]
    if not rows:
        return None
    widths = [len(r.values) for r in rows]
    width = max(set(widths), key=widths.count)  # the table's column count
    rows = [r for r in rows if len(r.values) == width]
    periods = next((p for r in rows if (p := resolve_periods(path, r))), None)
    if not periods:
        return None
    full = [i for i, p in enumerate(periods) if p.is_full_year]
    if not full:
        return None
    col = max(full, key=lambda i: periods[i].end)
    unit = _unit(blk.text, default=0.1)
    txn = bal = 0.0
    stated = None
    used = 0
    in_balances = False
    for r in rows:
        label = _WS.sub(" ", r.label).strip()
        v = abs(r.values[col] or 0.0)
        if _RPT_TOTAL.search(label):
            stated = v  # the table's own total; rows below it are outside it
            break
        if _RPT_SKIP.search(label):
            continue  # revenue, ratios: not related-party amounts
        # The "nature" column is usually filled only on the first row of each block, so a
        # balance block ("Net amount payable", "Guarantee") runs until a transaction type
        # ("Purchase of", "Sale of", "Remuneration"...) starts the next block.
        if _RPT_BALANCE.search(label):
            in_balances = True
        elif _RPT_TXN.search(label):
            in_balances = False
        if in_balances:
            bal += v
        else:
            txn += v
        used += 1
    p = blk.start_page
    return RelatedPartySummary(
        page=p,
        page_label=pdf.page(p).label,
        fiscal=periods[col].label,
        transactions_cr=round((stated if stated is not None else txn) * unit, 4),
        balances_cr=round(bal * unit, 4),
        basis="stated total" if stated is not None else "sum of rows",
        rows=used,
    )


_RPT_TOTAL = re.compile(r"(?i)^total\b.*related party transactions?\b(?!.*revenue)")
_RPT_SKIP = re.compile(
    r"(?i)revenue from operations|as a (?:%|percentage)|to revenue|^total\b|\(%\)|ratio"
)
_RPT_BALANCE = re.compile(
    r"(?i)outstanding|balance|closing|payable|receivable|net amount|as at\b|as on\b|"
    r"year[- ]end|^guarantee\b|guarantees? (?:given|outstanding)"
)
_RPT_TXN = re.compile(
    r"(?i)purchase|sale of|sales\b|remuneration|rent\b|dividend|interest|loan (?:taken|given|"
    r"repaid)|reimbursement|royalty|consideration|fees\b|consultancy|expenses|income\b|"
    r"contribution|commission|service|investment"
)


# --- concentration --------------------------------------------------------------------


class Concentration(Cited):
    party: str  # "customers" / "suppliers"
    top_n: int
    share_pct: float
    quote: str


_WORDNUM = {"one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "twenty": 20}
_CONC = re.compile(
    r"(?i)\btop\s+(one|two|three|five|ten|twenty|\d{1,2})\s+(customers?|clients?|suppliers?|"
    r"dealers?|distributors?)\b([^.]{0,160}?)(\d{1,3}(?:\.\d{1,2})?)\s?%"
)


def concentration(pdf: ParsedPdf, sections: dict[str, Section]) -> list[Concentration]:
    """Quantified 'top N customers/suppliers = X%' statements. Empty if none disclosed."""
    found: dict[tuple[str, int], Concentration] = {}
    order = [sections[n] for n in ("risk_factors", "our_business", "mdna") if n in sections]
    for sec in order:
        for p in range(sec.start_page, sec.end_page + 1):
            text = _WS.sub(" ", pdf.page(p).text)
            for m in _CONC.finditer(text):
                n = _WORDNUM.get(m[1].lower()) or int(m[1])
                party = "suppliers" if m[2].lower().startswith(("supplier",)) else "customers"
                key = (party, n)
                if key not in found:
                    found[key] = Concentration(
                        page=p,
                        page_label=pdf.page(p).label,
                        party=party,
                        top_n=n,
                        share_pct=float(m[4]),
                        quote=m[0][:300],
                    )
    return list(found.values())


# --- offer price ----------------------------------------------------------------------

_CUR = r"(?:₹|rs\.?|inr)\s*"
_PRICE = re.compile(r"(?i)at a price of\s*" + _CUR + r"(\d[\d,]*(?:\.\d+)?)")
_PREMIUM = re.compile(r"(?i)including a (?:share )?premium of\s*" + _CUR + r"(\d[\d,]*(?:\.\d+)?)")
_FACE = re.compile(r"(?i)face value of\s*" + _CUR + r"(\d+(?:\.\d+)?)\s*each")
# Definitions section: "Offer Price ₹ 790 per Equity Share, being the final price ..." or
# "The final price, in this case being ₹ 1,960 per Equity Share".
_DEFINED = re.compile(
    r"(?i)(?:offer price|final price)[^.]{0,60}?(?:being\s*)?"
    + _CUR
    + r"(\d[\d,]*(?:\.\d+)?)\s*(?:per equity share|,?\s*being the final price)"
)


def offer_price(pdf: ParsedPdf) -> float | None:
    """Final offer price per share from the cover page, cross-checked as premium + face value.

    Returns None when the price isn't fixed (DRHP/RHP show a price band or [●]).
    """
    text = _WS.sub(" ", pdf.text_range(1, min(6, pdf.page_count)))
    price = premium = face = None
    if m := _PRICE.search(text):
        price = _num(m[1])
    if m := _PREMIUM.search(text):
        premium = _num(m[1])
    if m := _FACE.search(text):
        face = float(m[1])
    if premium is not None and face is not None:
        implied = premium + face
        if price is None or abs(price - implied) > 0.01:
            return implied  # the cover price picked up a footnote mark; premium + FV is exact
    if price is None:
        # Cover may be a scanned image: use the defined term in the first ~30 pages.
        text = _WS.sub(" ", pdf.text_range(1, min(30, pdf.page_count)))
        if m := _DEFINED.search(text):
            price = _num(m[1])
    return price


# --- lender detection -----------------------------------------------------------------

_LENDER = re.compile(
    r"(?i)\b(non[- ]banking financial company|nbfc|housing finance company|hfcs?|"
    r"small finance bank|microfinance institution|nbfc-mfi|scheduled commercial bank)\b"
)


def is_lender(pdf: ParsedPdf, sections: dict[str, Section]) -> bool:
    """True when the issuer describes itself as a bank, NBFC or housing finance company.

    For lenders, loans given out are operating cash outflows, so negative operating cash
    flow is normal and the profit-vs-cash check does not apply.
    """
    sec = sections.get("our_business")
    pages = range(sec.start_page, min(sec.end_page, sec.start_page + 3) + 1) if sec else range(1, 6)
    text = " ".join(pdf.page(p).text for p in pages)
    return len(_LENDER.findall(text)) >= 2
