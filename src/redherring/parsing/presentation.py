"""Key operating / financial metrics tables in investor presentations.

Presentations filed with the exchange often carry a quarter-by-quarter KPI table, e.g.
(Ola Electric, Aug 2026, p.12):

    Key Operating Metrics   Q1 FY26  Q2 FY26  Q3 FY26  Q4 FY26  Q1 FY27
    Deliveries (units)                                 20,256   39,192
    Consolidated (in ₹cr)   Q1 FY26  ...
    Revenue from Operations 828      690      470      265      455
    Gross Margin (%)        25.8%    30.9%    34.3%    38.5%    30.5%

The table is read by position: a line with three or more period labels ("Q1 FY26",
"Q1FY26", "FY26") is a header; it opens a block whose name is the text left of / just
above it ("Consolidated", "Automotive Segment", "Key Operating Metrics"). Each later line
in the block is a row: label words on the left, values assigned to the nearest column.
Cells left blank stay blank (no shifting values into the wrong column).

Only rows we can name are kept: deliveries, orders, registrations (any block: they count
vehicles/units), and revenue / gross margin % from a block labelled "consolidated". Segment
rows are skipped, since a segment number doesn't settle a company-level promise.

Unsure: layouts differ by company and over time. Pages that aren't laid out as a table
(transposed tables, OCR'd scans) simply yield nothing; callers cross-check values across
presentations.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pymupdf
from pydantic import BaseModel

_PERIOD = re.compile(r"(?i)^(?:Q([1-4])\s*['’]?\s*)?FY\s*['’]?(\d{2})$")
_Q_ONLY = re.compile(r"(?i)^Q([1-4])['’]?$")
_FY_ONLY = re.compile(r"(?i)^FY['’]?(\d{2})$")
# header words that are columns but not periods we use ("Y-o-Y % Change", "9M'FY26", "H1FY25")
_OTHER_COL = re.compile(
    r"(?i)^(?:y-?o-?y|q-?o-?q|yoy|qoq|change|growth|(?:9m|h[12])['’]?\s*fy['’]?\d{2})$"
)
_NUM = re.compile(r"^\(?-?[\d,]+(?:\.\d+)?%?\)?$")

# row label -> (metric, unit); "consolidated" rows need a consolidated block
_ROWS: list[tuple[re.Pattern[str], str, str, bool]] = [
    (re.compile(r"(?i)^deliveries\b"), "deliveries", "units", False),
    (re.compile(r"(?i)^orders\b"), "orders", "units", False),
    (re.compile(r"(?i)^registrations\b"), "registrations", "units", False),
    (re.compile(r"(?i)^revenue(?: from operations)?$"), "revenue", "crore", True),
    (re.compile(r"(?i)^gross (?:profit )?margins? \(%\)$"), "gross margin", "%", True),
    (re.compile(r"(?i)^ebitda margins? \(%\)$"), "ebitda margin", "%", True),
    (re.compile(r"(?i)^pat margins? \(%\)$"), "pat margin", "%", True),
]
_NOT_CONSOLIDATED = re.compile(r"(?i)segment|automotive|\bauto\b|\bcell\b|standalone|subsidiar")


class KpiPoint(BaseModel):
    metric: str  # deliveries | orders | registrations | revenue | gross margin
    period: str  # "Q1FY26" or "FY26"
    value: float
    unit: str  # units | crore | %
    block: str  # header label, lower-cased
    page: int
    url: str | None = None
    filed: dt.date | None = None


def _value(tok: str) -> float | None:
    t = tok.strip()
    if not _NUM.match(t):
        return None
    neg = t.startswith("(") or t.startswith("-")
    t = t.strip("()%").lstrip("-").replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _lines(page: pymupdf.Page) -> list[list[tuple[float, float, float, str]]]:
    """Words grouped into visual lines: [(x0, x1, y, text), ...] sorted by x."""
    words = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines: list[list[tuple[float, float, float, str]]] = []
    last_y = None
    for w in words:
        y = (w[1] + w[3]) / 2
        if last_y is None or abs(y - last_y) > 3:
            lines.append([])
            last_y = y
        lines[-1].append((w[0], w[2], y, w[4]))
    return [sorted(ln) for ln in lines]


def _periods(line: list[tuple[float, float, float, str]]) -> list[tuple[float, str]]:
    """(x centre, 'Q1FY26' | 'FY26') for each period label in a line."""
    out, i = [], 0
    while i < len(line):
        x0, x1, _, t = line[i]
        if (m := _Q_ONLY.match(t)) and i + 1 < len(line) and _FY_ONLY.match(line[i + 1][3]):
            fy = _FY_ONLY.match(line[i + 1][3])[1]
            out.append(((x0 + line[i + 1][1]) / 2, f"Q{m[1]}FY{fy}"))
            i += 2
            continue
        if m := _PERIOD.match(t):
            out.append(((x0 + x1) / 2, f"Q{m[1]}FY{m[2]}" if m[1] else f"FY{m[2]}"))
        elif _OTHER_COL.match(t.strip("()")):
            out.append(((x0 + x1) / 2, ""))  # a column, but not one we read
        i += 1
    return out


def parse_page(page: pymupdf.Page, url: str | None = None, filed: dt.date | None = None):  # noqa: ANN201
    lines = _lines(page)
    out: list[KpiPoint] = []
    cols: list[tuple[float, str]] = []
    block = ""
    prev_text = ""
    page_text = page.get_text()
    consolidated_page = "consolidated" in page_text.lower() and not re.search(
        r"(?i)standalone", page_text
    )
    for ln in lines:
        text = " ".join(w[3] for w in ln)
        ps = _periods(ln)
        if sum(1 for _, p in ps if p) >= 3:
            cols = ps
            left = " ".join(w[3] for w in ln if w[1] < ps[0][0] - 15)
            block = (left or prev_text).lower()
            if consolidated_page and not _NOT_CONSOLIDATED.search(block):
                block = f"{block} (consolidated page)"
            # "Y-o-Y" + "% Change" side by side are one column
            merged: list[tuple[float, str]] = []
            for c in ps:
                if merged and not c[1] and not merged[-1][1] and c[0] - merged[-1][0] < 40:
                    continue
                merged.append(c)
            ps = merged
            prev_text = text
            continue
        prev_text = text
        if not cols:
            continue
        spacing = (
            min(b[0] - a[0] for a, b in zip(cols, cols[1:], strict=False)) if len(cols) > 1 else 60
        )
        first_x = cols[0][0] - spacing / 2
        label = " ".join(w[3] for w in ln if w[1] < first_x).strip()
        spec = next((r for r in _ROWS if r[0].match(label)), None)
        if spec is None:
            continue
        _, metric, unit, needs_consolidated = spec
        if needs_consolidated and "consolidated" not in block:
            continue
        if unit == "crore" and not re.search(r"(?i)₹\s*cr|in\s*cr|crs?\b|crore", block):
            continue  # money rows only when the block says ₹ crore
        seen: set[str] = set()
        for x0, x1, _, t in ln:
            if x1 < first_x:
                continue
            v = _value(t)
            if v is None:
                continue
            cx = (x0 + x1) / 2
            col_x, period = min(cols, key=lambda c: abs(c[0] - cx))
            if not period or abs(col_x - cx) > spacing * 0.6 or period in seen:
                continue
            if (unit == "%") != t.rstrip(")").endswith("%"):
                continue  # a % in a money row is a growth column; a bare number in a % row
            seen.add(period)
            out.append(
                KpiPoint(
                    metric=metric, period=period, value=v, unit=unit, block=block,
                    page=page.number + 1, url=url, filed=filed,
                )
            )  # fmt: skip
    return out


def parse_presentation(
    path: Path, url: str | None = None, filed: dt.date | None = None
) -> list[KpiPoint]:
    out: list[KpiPoint] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if not re.search(r"(?i)deliveries|orders|margins?\s*\(%\)|gross margin", text):
                continue
            out += parse_page(page, url=url, filed=filed)
    return out
