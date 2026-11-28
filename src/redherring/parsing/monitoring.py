"""Parse monitoring agency reports (SEBI ICDR Schedule XI) on the use of issue proceeds.

Verified on reports by ICRA (Ola), CRISIL (DOMS, Ola QIP) and CRISIL/ICRA (ideaForge),
2024-2026. The section "Progress in the object(s)" has one row per object with five values
in a fixed order, whatever the layout around them:

    amount proposed (current allocation) | utilised at start of quarter | during quarter |
    utilised at end of quarter | total unutilised

"NIL", "Nil" and "-" mean zero. One PDF can hold two reports (e.g. IPO and QIP proceeds);
each report starts with "Type of issue". Reports are split and labelled by issue type so
IPO and QIP money are never mixed.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from pydantic import BaseModel, Field

from redherring.parsing.pdf import ParsedPdf, extract_pages
from redherring.parsing.tables import TO_CRORE

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
# Amounts carry decimals or thousands separators; bare integers are serial numbers.
_VAL = r"(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+\.\d+|nil|-|–)"
_RUN = re.compile(rf"(?i)(?<![\w.,])({_VAL})\s+({_VAL})\s+({_VAL})\s+({_VAL})\s+({_VAL})(?![\w,])")
_RUN4 = re.compile(rf"(?i)(?<![\w.,])({_VAL})\s+({_VAL})\s+({_VAL})\s+({_VAL})(?![\w,])")
_SN = re.compile(r"(?<![\w.,])([1-9]|1[0-9])(?![\w.,%])")


class ObjectProgress(BaseModel):
    sn: int | None = Field(description="Serial number of the object in the report, if shown")
    label: str
    proposed_cr: float
    utilised_cr: float = Field(description="Cumulative, at the end of the quarter")
    unutilised_cr: float
    page: int


class MonitoringReport(BaseModel):
    source_path: str
    url: str | None = None
    issue_type: str = Field(description="'IPO', 'QIP', 'rights' or 'unknown'")
    quarter_ended: dt.date | None = None
    unit_to_crore: float = 1.0
    rows: list[ObjectProgress] = Field(default_factory=list)
    first_page: int = 1


def _num(tok: str) -> float:
    t = tok.strip().lower()
    return 0.0 if t in {"nil", "-", "–"} else float(t.replace(",", ""))


def _issue_type(text: str) -> str:
    t = text.lower()
    if "qualified institutional" in t or re.search(r"\bqip\b", t):
        return "QIP"
    if "initial public" in t or re.search(r"\bipo\b", t) or "public issue" in t:
        return "IPO"
    if "rights issue" in t:
        return "rights"
    return "unknown"


def _unit(text: str) -> float:
    t = re.sub(r"\s+", " ", text.lower())
    if re.search(r"(?:rs\.?|inr|₹)\s*\.?\s*(?:in\s+)?crores?|\[rs\.? ?crore\]|in crores?", t):
        return 1.0
    if re.search(r"(?:rs\.?|inr|₹)\s*\.?\s*(?:in\s+)?million|in million|₹ million", t):
        return TO_CRORE["million"]
    return 1.0


def _segments(pdf: ParsedPdf) -> list[tuple[int, int]]:
    """Page ranges, one per report, split where a page states the 'Type of issue'."""
    starts = [p.page for p in pdf.pages if re.search(r"(?i)type of issue", p.text)]
    if not starts:
        return [(1, pdf.page_count)]
    starts[0] = 1
    ends = [s - 1 for s in starts[1:]] + [pdf.page_count]
    return list(zip(starts, ends, strict=True))


def parse_monitoring_report(path: str | Path, url: str | None = None) -> list[MonitoringReport]:
    pdf = extract_pages(path)
    out = []
    for lo, hi in _segments(pdf):
        text = pdf.text_range(lo, hi)
        flat = re.sub(r"\s+", " ", text)
        typ = re.search(r"(?i)type of issue[^:]*:\s*(.{0,80})", flat)
        rep = MonitoringReport(
            source_path=str(path),
            url=url,
            first_page=lo,
            issue_type=_issue_type(typ[1] if typ else flat[:3000]),
        )
        if m := re.search(rf"(?i)quarter ended:?\s*({_MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})", flat):
            rep.quarter_ended = dt.datetime.strptime(f"{m[1]} {m[2]} {m[3]}", "%B %d %Y").date()
        # The progress table: from "Progress in the object" to the GCP / deployment section.
        in_table = False
        pending_sn: int | None = None  # serial number printed on the line above its values
        used_sn: set[int] = set()
        for p in range(lo, hi + 1):
            page = pdf.page(p)
            for ln in page.lines:
                if re.search(r"(?i)progress in the object", ln):
                    in_table = True
                    rep.unit_to_crore = _unit(" ".join(page.lines[:80]))
                    continue
                if in_table and re.search(
                    r"(?i)details of utili[sz]ation of proceeds stated as general|"
                    r"deployment of unutili[sz]ed|^\s*\(iii\)|^\s*5\.?\s*details",
                    ln,
                ):
                    in_table = False
                if not in_table:
                    continue
                if re.search(r"(?i)\btotal\b|sub\s*total", ln):
                    continue
                # Five values: proposed, start, during, end, unutilised (proposed = end +
                # unutilised). Some reports print "proposed" on separate lines and the row
                # has only start, during, end, unutilised: derive proposed from the identity.
                m = _RUN.search(ln)
                vals = None
                if m:
                    v = [_num(x) for x in m.groups()]
                    if abs(v[0] - (v[3] + v[4])) <= 0.02 * max(v[0], 1.0):
                        vals = v
                if vals is None:
                    m = _RUN4.search(ln)
                    if not m or not (_SN.search(ln[: m.start()]) or pending_sn):
                        if lead := re.match(r"\s*([1-9]|1[0-9])\b", ln):
                            pending_sn = int(lead[1])
                        continue
                    b, d, e, u = (_num(x) for x in m.groups())
                    vals = [e + u, b, d, e, u]
                before = ln[: m.start()]
                sn = _SN.findall(before)
                if not sn and pending_sn and pending_sn not in used_sn:
                    sn = [str(pending_sn)]
                pending_sn = None
                if sn:
                    used_sn.add(int(sn[-1]))
                k = rep.unit_to_crore
                vals = [v * k for v in vals]
                label = re.sub(
                    r"\s{2,}", " ", re.sub(r"(?i)\b(no|yes|same as above)\b", "", before)
                )
                rep.rows.append(
                    ObjectProgress(
                        sn=int(sn[-1]) if sn else None,
                        label=label.strip(" -") or f"row {len(rep.rows) + 1}",
                        proposed_cr=round(vals[0], 4),
                        utilised_cr=round(vals[3], 4),
                        unutilised_cr=round(vals[4], 4),
                        page=p,
                    )
                )
        out.append(rep)
    return out
