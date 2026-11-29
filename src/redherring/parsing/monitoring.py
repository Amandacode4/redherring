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
from redherring.parsing.tables import (
    TO_CRORE,  # noqa: F811
    page_lines,
)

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


class Reallocation(BaseModel):
    from_sn: int
    to_sn: int
    amount_cr: float


class MonitoringReport(BaseModel):
    source_path: str
    url: str | None = None
    issue_type: str = Field(description="'IPO', 'QIP', 'rights' or 'unknown'")
    quarter_ended: dt.date | None = None
    unit_to_crore: float = 1.0
    rows: list[ObjectProgress] = Field(default_factory=list)
    first_page: int = 1
    # From section 4(i) "Cost of object(s)", when present:
    object_names: dict[int, str] = Field(default_factory=dict)
    reallocations: list[Reallocation] = Field(default_factory=list)
    approval_note: str | None = None
    cost_page: int | None = None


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


_FLOW = re.compile(
    r"(?i)INR\s*([\d,]+(?:\.\d+)?)\s*(?:crores?)?\s*allocated\s+out\s+of\s+Object\s*(\d+)"
)


def parse_cost_of_objects(path: str | Path, pdf: ParsedPdf, lo: int, hi: int):  # noqa: ANN201
    """Section 4(i): object names (Item Head column), reallocations stated in the comments
    ("INR 300 crore allocated out of Object 1" in row 6 = 300 moved from 1 to 6) and the
    approval footnote. Returns (names, reallocations, approval_note, page)."""
    start = next(
        (p for p in range(lo, hi + 1) if re.search(r"(?i)cost of object", pdf.page(p).text)), None
    )
    if start is None:
        return {}, [], None, None
    # Collect positioned lines after the table header, until the Total row.
    rows: list[tuple[int, float, list]] = []  # (page, y, words)
    header_x: dict[str, float] = {}
    done = False
    for p in range(start, min(hi, start + 3) + 1):
        in_table = p != start
        for ln in page_lines(path, p):
            t = ln.text
            if re.search(r"(?i)progress in the object|^\s*total\b", t):
                done = True
                break
            if not in_table:
                if re.search(r"(?i)\bitem\s+head\b", t):
                    header_x["item"] = next(w.x0 for w in ln.words if w.text.lower() == "item")
                    if r := next((w.x0 for w in ln.words if w.text.lower() == "reason"), None):
                        header_x["reason"] = r
                    in_table = True
                continue
            rows.append((p, ln.y, ln.words))
        if done:
            break
    if not rows or "item" not in header_x:
        return {}, [], None, start
    item_lo = header_x["item"] - 45
    anchors = [
        i
        for i, (_, _, ws) in enumerate(rows)
        if ws and re.fullmatch(r"[1-9]|1[0-9]", ws[0].text) and ws[0].x0 < item_lo
    ]
    if not anchors:
        return {}, [], None, start
    # Assign every line to the nearest anchor on its page by vertical position; lines at
    # the top of a page that has no nearby anchor continue the previous page's last row.
    owner: dict[int, int] = {}
    for i, (pg, y, _) in enumerate(rows):
        same = [a for a in anchors if rows[a][0] == pg]
        prev = [a for a in anchors if rows[a][0] < pg]
        best = min(same, key=lambda a: abs(rows[a][1] - y)) if same else None
        if best is None or (
            prev and y < rows[same[0]][1] and rows[same[0]][1] - y > 45 and best == same[0]
        ):
            best = prev[-1] if prev else best
        if best is not None:
            owner[i] = best
    names: dict[int, str] = {}
    hi_x = header_x.get("reason", 1e9) - 2
    for a in anchors:
        sn = int(rows[a][2][0].text)
        src_x = next((w.x0 for w in rows[a][2][1:] if re.match(r"(?i)same|-prosp", w.text)), None)
        item_hi = src_x if src_x else header_x["item"] + 80
        name_words = []
        for i in sorted(k for k, o in owner.items() if o == a):
            name_words += [w.text for w in rows[i][2] if item_lo < w.x0 < item_hi - 2]
        name = re.sub(r"\s+", " ", " ".join(name_words)).strip(" -")
        name = re.sub(r"^[^A-Za-z]*\)\s*|\s+\d{1,2}$|\s*\(the$", "", name).strip()
        if re.search(r"[A-Za-z]{4}", name):
            names[sn] = name
    # Reallocations: read the comments column as one stream, and give each "INR X crore
    # allocated out of Object k" to the row nearest its word "allocated" (the phrase can
    # start on the line between two rows).
    src_x0 = min(
        (w.x0 for a in anchors for w in rows[a][2][1:] if re.match(r"(?i)same|-prosp", w.text)),
        default=header_x["item"] + 80,
    )
    toks: list[tuple[str, int]] = []  # (word, row index)
    for i, (_, _, ws) in enumerate(rows):
        toks += [(w.text, i) for w in ws if src_x0 + 150 < w.x0 < hi_x and w.text != "N.A."]
    stream, starts = "", []
    for t, _ in toks:
        starts.append(len(stream))
        stream += t + " "
    flows: list[Reallocation] = []
    for m in _FLOW.finditer(stream):
        k = stream.find("allocated", m.start())
        ti = max(j for j, st in enumerate(starts) if st <= k)
        row_i = toks[ti][1]
        pg, y, _ = rows[row_i]
        same = [a for a in anchors if rows[a][0] == pg] or anchors
        dest = min(same, key=lambda a: abs(rows[a][1] - y) if rows[a][0] == pg else 1e9)
        to_sn, frm = int(rows[dest][2][0].text), int(m[2])
        if frm != to_sn:
            flows.append(
                Reallocation(from_sn=frm, to_sn=to_sn, amount_cr=float(m[1].replace(",", "")))
            )
    approval = None
    flat = re.sub(r"\s+", " ", pdf.text_range(start, min(hi, start + 3)))
    if m := re.search(r"\*\s*As per (.{10,220}?)(?:,? the cost and objects|\.\s)", flat):
        approval = "As per " + m[1].strip()
    return names, flows, approval, start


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
        if rep.issue_type in ("IPO", "unknown"):
            names, flows, approval, cpage = parse_cost_of_objects(path, pdf, lo, hi)
            rep.object_names, rep.reallocations = names, flows
            rep.approval_note, rep.cost_page = approval, cpage
        out.append(rep)
    return out
