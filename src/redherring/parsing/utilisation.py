"""Parse Regulation 32 'Statement of Deviation / Variation in utilisation of funds raised'.

The format comes from SEBI circular CIR/CFD/CMD1/162/2019: a key-value block ("Is there a
Deviation / Variation in use of funds raised: Yes/No", "Report filed for Quarter ended")
followed by an object-wise table with "Original Allocation" and "Funds Utilised" columns.
Some filers paste the table as an image; then only the key-value block is readable.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from pydantic import BaseModel, Field

from redherring.parsing.pdf import extract_pages
from redherring.parsing.tables import TO_CRORE, is_value_token, page_lines, parse_number

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


class UtilisationRow(BaseModel):
    object: str
    allocation_cr: float | None = None
    utilised_cr: float | None = None
    page: int


class DeviationStatement(BaseModel):
    source_path: str
    url: str | None = None
    quarter_ended: dt.date | None = None
    issue_type: str = Field(description="'IPO', 'QIP', 'rights' or 'unknown'")
    deviation: bool | None = None
    rows: list[UtilisationRow] = Field(default_factory=list)
    total_allocation_cr: float | None = None
    total_utilised_cr: float | None = None


def _issue_type(text: str) -> str:
    t = text.lower()
    qip = "qualified institutional" in t or re.search(r"\bqip\b", t)
    if qip and not re.search(r"initial public offer|\bipo\b", t):
        return "QIP"
    if re.search(r"initial public offer|\bipo\b|public issue", t):
        return "IPO"
    if "rights issue" in t:
        return "rights"
    return "unknown"


def _unit(text: str) -> float:
    m = re.search(
        r"(?i)(?:₹|rs\.?|inr)\s*(?:in\s*)?(crores?|million|lakhs?)|"
        r"(\d[\d,.]*)\s*(crores?|million|lakhs?)",
        text,
    )
    if not m:
        return 1.0
    unit = (m[1] or m[3]).lower().rstrip("s")
    return TO_CRORE.get(unit, 1.0)


def parse_deviation_statement(path: str | Path, url: str | None = None) -> DeviationStatement:
    pdf = extract_pages(path)
    text = pdf.text_range(1, pdf.page_count)
    flat = re.sub(r"\s+", " ", text)
    out = DeviationStatement(source_path=str(path), url=url, issue_type=_issue_type(flat))
    if m := re.search(
        r"(?i)deviation\s*/?\s*variation in (?:the )?use of funds raised\s*:?\s*"
        r"(yes|no)\b",
        flat,
    ):
        out.deviation = m[1].lower() == "yes"
    if m := re.search(rf"(?i)quarter ended\s*:?\s*({_MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})", flat):
        out.quarter_ended = dt.datetime.strptime(f"{m[1]} {m[2]} {m[3]}", "%B %d %Y").date()

    # Object-wise table: find the header with "Utilised" and read rows below it.
    for p in range(1, pdf.page_count + 1):
        lines = page_lines(path, p)
        hdr = next(
            (i for i, ln in enumerate(lines) if re.search(r"(?i)utili[sz]ed", ln.text)), None
        )
        if hdr is None:
            continue
        # Header cells wrap over several lines: look a few lines around for "Allocation".
        area = lines[max(0, hdr - 4) : hdr + 4]
        alloc_words = [w for ln in area for w in ln.words if "llocation" in w.text]
        if not alloc_words:
            continue
        util_x = next(w.xc for w in lines[hdr].words if re.search(r"(?i)utili[sz]ed", w.text))
        alloc_x = min(alloc_words, key=lambda w: w.xc).xc  # leftmost = original allocation
        unit = _unit(flat)
        done = False
        page_no, body = p, lines[hdr + 1 :]
        while not done:
            for ln in body:
                vals = [w for w in ln.words if is_value_token(w.text)]
                if not vals or re.search(r"(?i)llocation|utili[sz]ed", ln.text):
                    continue
                label_words = [w.text for w in ln.words if w.x1 < min(v.x0 for v in vals)]
                label = " ".join(t for t in label_words if t not in {"₹", "Rs.", "Not", "INR"})
                alloc = min(vals, key=lambda w: abs(w.xc - alloc_x))
                util = min(vals, key=lambda w: abs(w.xc - util_x))
                a = (
                    round(parse_number(alloc.text) * unit, 4)
                    if abs(alloc.xc - alloc_x) < 45
                    else None
                )
                u = round(parse_number(util.text) * unit, 4) if abs(util.xc - util_x) < 45 else None
                if re.match(r"(?i)^total\b", label):
                    out.total_allocation_cr, out.total_utilised_cr = a, u
                    done = True
                    break
                if a is not None or u is not None:
                    # Labels often wrap onto neighbouring lines; rows are matched by amount.
                    label = label or f"(row {len(out.rows) + 1})"
                    out.rows.append(
                        UtilisationRow(object=label, allocation_cr=a, utilised_cr=u, page=page_no)
                    )
            # Tables continue on the next page until a Total row (at most 2 more pages).
            page_no += 1
            if done or page_no > min(pdf.page_count, p + 2):
                break
            body = page_lines(path, page_no)
        break
    return out
