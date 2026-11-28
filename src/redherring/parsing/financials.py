"""Pull key financial line items (₹ crore, by period) out of a DRHP/RHP/prospectus.

Search order per item: the Offer Document Summary (front pages, standard format under
SEBI ICDR), then the restated financial information, then MD&A, then anywhere. The first
row whose columns map cleanly to periods and whose unit is stated wins. Values are only
ever copied from the document and converted to crore; nothing is estimated.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from redherring.parsing.pdf import ParsedPdf, Section
from redherring.parsing.tables import read_series

LINE_ITEMS: dict[str, re.Pattern[str]] = {
    "revenue": re.compile(r"(?i)^revenue from operations\b(?!.*\b(split|by|growth|per)\b)"),
    "total_income": re.compile(r"(?i)^total income\b(?!.*related)"),
    "pat": re.compile(
        r"(?i)^(restated )?(net )?(profit|loss)\s*/?\s*(\(\s*(profit|loss)\s*\)\s*)?"
        r"(after tax )?for the (year|period)(?!.*(attributable|margin))"
    ),
    "cfo": re.compile(r"(?i)^net cash.{0,45}operating activities"),
    "net_worth": re.compile(r"(?i)^(net worth|total equity)\b(?! and)"),
    "total_borrowings": re.compile(r"(?i)^total borrowings"),
}


class LineItem(BaseModel):
    name: str
    page: int = Field(description="1-based PDF page the row was read from")
    page_label: str | None = None
    values: dict[str, float | None] = Field(description="period label -> ₹ crore")
    full_years: list[str] = Field(description="Full fiscal-year labels, oldest first")


class Financials(BaseModel):
    source_path: str
    items: dict[str, LineItem] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)

    def fy(self, name: str) -> list[tuple[str, float | None]]:
        """(FY label, value) oldest first, full fiscal years only."""
        it = self.items.get(name)
        return [(p, it.values[p]) for p in it.full_years] if it else []


def search_order(pdf: ParsedPdf, sections: dict[str, Section]) -> list[list[int]]:
    n = pdf.page_count
    rf = sections.get("risk_factors")
    summary = list(range(1, rf.start_page)) if rf else list(range(1, min(n, 40) + 1))
    order = [summary]
    for name in ("financial_information", "mdna"):
        if name in sections:
            s = sections[name]
            order.append(list(range(s.start_page, s.end_page + 1)))
    seen = {p for grp in order for p in grp}
    order.append([p for p in range(1, n + 1) if p not in seen])
    return order


def extract_financials(
    path: str | Path, pdf: ParsedPdf, sections: dict[str, Section]
) -> Financials:
    out = Financials(source_path=str(path))
    order = search_order(pdf, sections)
    for name, rx in LINE_ITEMS.items():
        series = None
        for pages in order:
            series = read_series(path, pages, rx, name)
            if series and any(p.is_full_year for p in series.periods):
                break
            series = None
        if series is None:
            out.missing.append(name)
            continue
        out.items[name] = LineItem(
            name=name,
            page=series.page,
            page_label=pdf.page(series.page).label,
            values=series.values,
            full_years=[p.label for p, _ in series.full_years()],
        )
    return out
