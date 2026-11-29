"""Positional table reading for offer-document PDFs.

Text extraction alone loses column structure (headers wrap over several lines, columns are
oldest-first in some documents and newest-first in others). Here we rebuild rows from word
coordinates and map each value column to the header tokens printed above it.

Everything is deterministic; callers must still sanity-check what they get and report
"couldn't read" instead of guessing.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pymupdf

from redherring.parsing.pdf import ocr_textpage

_NUM = re.compile(r"^\(?-?(?:\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?\)?[*#^]*$")
_DASH = {"-", "–", "—", "nil", "Nil", "NIL"}
_YEAR = re.compile(r"(?<!\d)(20\d{2}|19\d{2})(?!\d)")
_FY_SHORT = re.compile(r"(?i)^(?:fy|fiscal)[\s'-]*(\d{2,4})$")
MONTHS = {calendar.month_name[i].lower(): i for i in range(1, 13)}
_STUB_WORDS = {"three": 3, "six": 6, "nine": 9, "3": 3, "6": 6, "9": 9}


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    page: int
    y: float
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


@dataclass
class Row:
    page: int
    label: str
    values: list[float | None]
    xs: list[float]
    line_index: int


@dataclass
class Period:
    """A reporting period. `months` is 12 for a full fiscal year."""

    end: dt.date
    months: int = 12

    @property
    def label(self) -> str:
        if self.months == 12 and self.end.month == 3:
            return f"FY{self.end.year}"
        return f"{self.months}M to {self.end.isoformat()}"

    @property
    def is_full_year(self) -> bool:
        return self.months == 12


@dataclass
class Series:
    """One line item across periods, in ₹ crore, with its source page."""

    label: str
    page: int
    values: dict[str, float | None] = field(default_factory=dict)  # period label -> value
    periods: list[Period] = field(default_factory=list)

    def full_years(self) -> list[tuple[Period, float | None]]:
        """Full fiscal years, oldest first."""
        out = [(p, self.values[p.label]) for p in self.periods if p.is_full_year]
        return sorted(out, key=lambda t: t[0].end)


def parse_number(tok: str) -> float | None:
    """'(1,234.50)' -> -1234.5; '-' / 'Nil' -> 0.0. Raises ValueError if not a number."""
    t = tok.strip().rstrip("*#^")
    if t in _DASH:
        return 0.0
    if not _NUM.match(t):
        raise ValueError(tok)
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").replace(",", "")
    v = float(t)
    return -v if neg else v


def is_value_token(tok: str, allow_int: bool = False) -> bool:
    t = tok.strip().rstrip("*#^")
    if t in _DASH:
        return True
    if not _NUM.match(t):
        return False
    if allow_int:
        return True
    # Financial values are formatted (decimals, thousands commas, or parentheses); bare
    # integers like "31" or "2023" are dates in headers.
    return "." in t or "," in t or t.startswith("(")


@lru_cache(maxsize=8)
def _open(path: str) -> pymupdf.Document:
    return pymupdf.open(path)


@lru_cache(maxsize=2048)
def page_lines(
    path: str | Path, page: int, y_tol: float = 3.0, force_ocr: bool = False
) -> list[Line]:
    """Visual lines on a 1-based page, words grouped by vertical position."""
    doc = _open(str(path))
    pg = doc[page - 1]
    raw = [] if force_ocr else pg.get_text("words")
    if not raw and (tp := ocr_textpage(pg)) is not None:  # scanned page, or forced
        raw = pg.get_text("words", textpage=tp)
    words = [Word(w[0], w[1], w[2], w[3], w[4]) for w in raw]
    words.sort(key=lambda w: ((w.y0 + w.y1) / 2, w.x0))
    lines: list[Line] = []
    for w in words:
        yc = (w.y0 + w.y1) / 2
        if lines and abs(lines[-1].y - yc) <= y_tol:
            lines[-1].words.append(w)
        else:
            lines.append(Line(page=page, y=yc, words=[w]))
    for ln in lines:
        ln.words.sort(key=lambda w: w.x0)
    return lines


def split_row(line: Line, allow_int: bool = False) -> tuple[str, list[Word]]:
    """Label = words before the first trailing run of value tokens; values = that run."""
    ws = line.words
    i = len(ws)
    while i > 0 and is_value_token(ws[i - 1].text, allow_int):
        i -= 1
    label = " ".join(w.text for w in ws[:i])
    return label, ws[i:]


def find_rows(
    path: str | Path,
    pages: range | list[int],
    label_rx: re.Pattern[str],
    min_values: int = 2,
    allow_int: bool = False,
    indent_tol: float = 60.0,
) -> list[Row]:
    """Rows whose label matches. The label must start within `indent_tol` points of the
    page's left text edge, so the same words in a later column (e.g. "Revenue from
    operations" as the nature of a related-party transaction) don't match."""
    rows = []
    doc = _open(str(path))
    for p in pages:
        if p < 1 or p > doc.page_count:
            continue
        lines = page_lines(path, p)
        if not lines:
            continue
        left = sorted(ln.words[0].x0 for ln in lines)[len(lines) // 20]  # ~5th percentile
        for i, ln in enumerate(lines):
            label, vals = split_row(ln, allow_int)
            label_n = re.sub(r"\s+", " ", label).strip()
            if ln.words[0].x0 > left + indent_tol:
                continue
            if len(vals) >= min_values and label_rx.search(label_n):
                rows.append(
                    Row(
                        page=p,
                        label=label_n,
                        values=[parse_number(v.text) for v in vals],
                        xs=[v.xc for v in vals],
                        line_index=i,
                    )
                )
    return rows


def _nearest(xs: list[float], x: float, max_dist: float) -> int | None:
    best = min(range(len(xs)), key=lambda i: abs(xs[i] - x))
    return best if abs(xs[best] - x) <= max_dist else None


def _header_lines_above(path: str | Path, row: Row, max_lines: int = 40) -> list[Line]:
    """Non-data lines above the row (closest first), continuing onto the previous page."""
    out: list[Line] = []
    lines = page_lines(path, row.page)[: row.line_index]
    page = row.page
    for _ in range(2):  # this page, then the previous one (tables split across pages)
        for ln in reversed(lines):
            _, vals = split_row(ln)
            if len(vals) >= 2:
                continue  # a data row
            out.append(ln)
            if len(out) >= max_lines:
                return out
        page -= 1
        if page < 1:
            break
        lines = page_lines(path, page)
    return out


def _month_token(text: str) -> str | None:
    """Month name, only if capitalised ("may" the verb is not May)."""
    t = text.strip(",.()")
    return t.lower() if t[:1].isupper() and t.lower() in MONTHS else None


def resolve_periods(path: str | Path, row: Row, max_dist: float = 70.0) -> list[Period] | None:
    """Map each value column of `row` to a reporting period using header tokens above it.

    Returns None if any column can't be resolved unambiguously.
    """
    n = len(row.xs)
    years: list[int | None] = [None] * n
    months: list[int | None] = [None] * n
    stub: list[int | None] = [None] * n
    fiscal_word: list[bool] = [False] * n
    for ln in _header_lines_above(path, row):
        ws = ln.words
        line_years: list[tuple[int, int]] = []  # (word index, year)
        for i, w in enumerate(ws):
            t = w.text.strip(",.#*^()")
            m_split = re.fullmatch(r"(?:FY|Fiscal)?\s*'?(20\d{2})\s*[-–/]\s*(\d{2})", t, re.I)
            m_short = _FY_SHORT.match(t)
            if m_split:  # "2022-23" = fiscal year ending March 2023
                line_years.append((i, int(m_split[1][:2] + m_split[2])))
            elif m_short and len(m_short[1]) == 2:
                line_years.append((i, 2000 + int(m_short[1])))
            elif (m := _YEAR.fullmatch(t)) or (m := _YEAR.search(t)):
                line_years.append((i, int(m[1])))
        attached: set[int] = set()
        for i, y in line_years:
            col = _nearest(row.xs, ws[i].xc, max_dist)
            if col is None:
                continue
            if years[col] is None:
                years[col] = y
                if not _YEAR.fullmatch(ws[i].text.strip(",.#*^()")):
                    fiscal_word[col] = True  # "2022-23", "FY23": a fiscal year by itself
            # "March 31, 2023" / "31 March 2023": month within 3 words before the year
            for j in range(max(0, i - 3), i):
                t = _month_token(ws[j].text)
                if t:
                    attached.add(j)
                    if months[col] is None:
                        months[col] = MONTHS[t]
        for j, w in enumerate(ws):
            t = w.text.strip(",.").lower()
            col = _nearest(row.xs, w.xc, max_dist + 30)
            if col is None:
                continue
            month = _month_token(w.text)
            if month and j not in attached and months[col] is None:
                months[col] = MONTHS[month]
            if t in _STUB_WORDS and stub[col] is None:
                stub[col] = _STUB_WORDS[t]
            if t in {"fiscal", "fy", "financial"}:
                fiscal_word[col] = True
        if all(y is not None for y in years) and all(
            m is not None or f for m, f in zip(months, fiscal_word, strict=True)
        ):
            break
    if any(y is None for y in years):
        return None
    periods = []
    for y, m, s in zip(years, months, stub, strict=True):
        month = m or 3  # "Fiscal 2023" = year ending March 31, 2023
        last_day = (dt.date(y + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)).day
        months_n = s if s else (12 if month == 3 else {6: 3, 9: 6, 12: 9}.get(month, 12))
        periods.append(Period(end=dt.date(y, month, last_day), months=months_n))
    if len({p.label for p in periods}) != len(periods):
        return None  # duplicate columns: header misread
    return periods


_UNIT = re.compile(
    r"(?i)(?:₹|rs\.?|inr)\s*(?:in\s*)?(million|mn|lakhs?|lacs?|crores?|cr\b)|"
    r"in\s*(?:₹|rs\.?|inr)\s*(million|mn|lakhs?|lacs?|crores?)|"
    r"(?:₹|inr|rs\.?)\s*(million|mn|lakhs?|crores?)"
)
TO_CRORE = {"million": 0.1, "mn": 0.1, "lakh": 0.01, "lac": 0.01, "crore": 1.0, "cr": 1.0}


def detect_unit(path: str | Path, row: Row) -> float | None:
    """Multiplier converting the row's values to ₹ crore, from the nearest unit note above."""
    for ln in _header_lines_above(path, row, max_lines=80):
        m = _UNIT.search(ln.text)
        if m:
            unit = next(g for g in m.groups() if g).lower().rstrip("s")
            return TO_CRORE.get(unit)
    return None


def read_series(
    path: str | Path,
    pages: range | list[int],
    label_rx: re.Pattern[str],
    name: str,
    default_unit: float | None = None,
) -> Series | None:
    """First row matching `label_rx` whose periods and unit both resolve, in ₹ crore."""
    for row in find_rows(path, pages, label_rx):
        periods = resolve_periods(path, row)
        if periods is None:
            continue
        unit = detect_unit(path, row) or default_unit
        if unit is None:
            continue
        s = Series(label=name, page=row.page, periods=periods)
        for p, v in zip(periods, row.values, strict=True):
            s.values[p.label] = None if v is None else round(v * unit, 4)
        return s
    return None
