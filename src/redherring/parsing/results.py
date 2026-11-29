"""Consolidated revenue from quarterly results filings (SEBI LODR Reg 33).

Used to settle revenue promises against official numbers instead of what management
later said on calls. Deliberately narrow and strict:

- consolidated statements only (promises are about the company, not one entity);
- revenue from operations only (growth is computed in code from two periods);
- columns are identified from their header dates; a column whose date can't be read
  is ignored;
- many filings are scanned or OCR'd ("1.214" for 1,214, "4B" for 48). A row with any
  unreadable value is skipped, and every figure is cross-checked across filings: each
  quarter appears in its own filing and again, a year later, as the comparison column.
  Disagreeing copies are dropped (see `consolidate`).
"""

from __future__ import annotations

import datetime as dt
import gc
import re
from pathlib import Path

import pymupdf
from pydantic import BaseModel

from redherring.parsing.pdf import extract_pages, tessdata_dir
from redherring.parsing.tables import page_lines

_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        1,
    )
}
_MON3 = {k[:3]: v for k, v in _MONTHS.items()}
# Label may carry a roman numeral or OCR debris ("I.", "|,") before it.
_REV = re.compile(r"(?i)^[\W\divxl]{0,6}\s*revenue from operations\b")
_NUM = re.compile(r"^\(?-?\d[\d,]*(?:\.\d+)?\)?$")


class ResultPoint(BaseModel):
    period_end: dt.date
    months: int  # 3 = quarter, 12 = fiscal year
    revenue_raw: float  # in the filing's unit
    page: int
    url: str | None = None
    filed: dt.date | None = None
    current_column: bool  # True if this is the filing's own (latest) period


def _last_day(y: int, m: int) -> dt.date:
    return dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)


def _dates_in(text: str) -> list[tuple[int, dt.date]]:
    """(position, date) for every date in a header text, in reading order."""
    out = []
    pats = [
        (r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", lambda m: (int(m[3]), int(m[2]))),
        (
            r"(\d{1,2})[\s-]*([A-Za-z]{3,9})[,\s-]+(\d{2,4})",
            lambda m: (int(m[3]) + (2000 if len(m[3]) == 2 else 0), _MON3.get(m[2][:3].lower())),
        ),
        (
            r"([A-Za-z]{3,9})\s+(\d{1,2})\s*,\s*(\d{4})",
            lambda m: (int(m[3]), _MON3.get(m[1][:3].lower())),
        ),
    ]
    for rx, conv in pats:
        for m in re.finditer(rx, text):
            try:
                y, mo = conv(m)
            except (TypeError, ValueError):
                continue
            if mo and 1 <= mo <= 12 and 2015 <= y <= 2040:
                out.append((m.start(), _last_day(y, mo)))
    out.sort()
    dedup: list[tuple[int, dt.date]] = []
    for pos, d in out:
        if not dedup or pos - dedup[-1][0] > 3:
            dedup.append((pos, d))
    return dedup


def _column_dates(header_lines, xs: list[float], max_dist: float = 40.0):  # noqa: ANN001
    """Date for each value column from the header words printed above it (by position).

    Handles headers split over lines ("September  June ..." above "30,2026  30,2026 ...")
    and full dates ("30.09.2026"). Returns None if any column can't be dated.
    """
    full: list[tuple[float, dt.date]] = []
    years: list[tuple[float, int]] = []
    months: list[tuple[float, int]] = []
    for ln in header_lines:
        for w in ln.words:
            t = w.text.strip("()")
            if m := re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", t):
                if 1 <= int(m[2]) <= 12:
                    full.append((w.xc, _last_day(int(m[3]), int(m[2]))))
                continue
            if m := re.fullmatch(r"(\d{1,2})[-\s]([A-Za-z]{3})[a-z]*[-\s,]+(\d{2}|\d{4})", t):
                mo = _MON3.get(m[2].lower())
                if mo:
                    y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
                    full.append((w.xc, _last_day(y, mo)))
                continue
            # A year must be the token itself ("2026", "30,2026", "2026)"), not part of a
            # code like the CIN "L74999KA2017PLC099619" in the letterhead.
            if m := re.fullmatch(r"(?:\d{1,2}[,.]?)?(20[1-4]\d)[,.)\]|]*", t):
                years.append((w.xc, int(m[1])))
            mo = _MON3.get(re.sub(r"[^a-z]", "", t.lower())[:3])
            if mo and re.fullmatch(r"[A-Za-z]{3,9}[.,]?", t):
                months.append((w.xc, mo))
    out = []
    for x in xs:
        near_full = [d for fx, d in full if abs(fx - x) <= max_dist]
        if near_full:
            out.append(min(near_full, key=lambda d: 0))
            continue
        ys = sorted(((abs(yx - x), y) for yx, y in years if abs(yx - x) <= max_dist))
        ms = sorted(((abs(mx - x), mo) for mx, mo in months if abs(mx - x) <= max_dist + 20))
        if not ys or not ms:
            return None
        out.append(_last_day(ys[0][1], ms[0][1]))
    return out


def _value(tok: str) -> float | None:
    t = tok.strip().rstrip("*#^")
    if not _NUM.match(t):
        return None
    neg = t.startswith("(")
    t = t.strip("()")
    v = float(t.replace(",", ""))
    return -v if neg else v


def parse_results(
    path: str | Path, url: str | None = None, filed: dt.date | None = None, force_ocr: bool = False
) -> list[ResultPoint]:
    """Consolidated revenue points from one results filing. If nothing is found and OCR is
    available, the filing is re-read with OCR (some embed an unreadable text layer)."""
    out = _parse(path, url, filed, force_ocr)
    if not out and not force_ocr and tessdata_dir() and text_layer_unreadable(path):
        out = _parse(path, url, filed, True)
    pymupdf.TOOLS.store_shrink(100)  # free MuPDF's page cache between filings
    gc.collect()
    return out


_COMMON = re.compile(r"(?i)\b(the|and|of|to|for|in|on|is|with|by|as|at|from|limited|company)\b")


def text_layer_unreadable(path: str | Path, pages: int = 12) -> bool:
    """Does any page carry a garbled text layer (worth re-reading with OCR)? Pages with no
    text at all are already OCR'd on the first pass; a clean letter that simply has no
    results table is not retried (re-OCRing 18 such Swiggy filings cost minutes and
    hundreds of MB)."""
    with pymupdf.open(path) as doc:
        for i in range(min(pages, doc.page_count)):
            text = doc[i].get_text()
            words = re.findall(r"[A-Za-z]{2,}", text)
            if len(words) >= 60 and len(_COMMON.findall(text)) / len(words) < 0.15:
                return True
    return False


def _parse(path, url, filed, force_ocr: bool) -> list[ResultPoint]:  # noqa: ANN001
    pdf = extract_pages(path, force_ocr=force_ocr)
    out: list[ResultPoint] = []
    for page in pdf.pages:
        head = " ".join(page.lines[:20]).lower()
        if "consolidated" not in head or "standalone" in head:
            continue
        lines = page_lines(path, page.page, force_ocr=force_ocr)
        idx = next((i for i, ln in enumerate(lines) if _REV.search(ln.text)), None)
        if idx is None:
            continue
        row = lines[idx]
        label_end = max(w.x1 for w in row.words if re.search(r"(?i)operations", w.text))
        toks = [w for w in row.words if w.x0 > label_end]
        hdr_idx = idx
        if not toks:
            # Heading with sub-rows ("(a) Revenue", "(b) Other operating revenue"): use the
            # "Total revenue from operations" line beneath it.
            total_rx = re.compile(r"(?i)total\s+revenue\s+from\s+operations")
            below = range(idx + 1, min(idx + 8, len(lines)))
            tot = next((j for j in below if total_rx.search(lines[j].text)), None)  # fmt: skip
            if tot is None:
                continue
            row = lines[tot]
            label_end = max(
                w.x1 for w in row.words if re.search(r"(?i)operations|\(a\+b\)", w.text)
            )
            toks = [w for w in row.words if w.x0 > label_end]
        texts = [w.text.strip().rstrip("*#^") for w in toks]
        # In an all-integer table (e.g. Rs crore, no decimals), "2.253" is an OCR'd 2,253.
        if (
            texts
            and all(re.fullmatch(r"\(?\d[\d,]*\)?|\d\.\d{3}", t) for t in texts)
            and any(re.fullmatch(r"\d\.\d{3}", t) for t in texts)
        ):
            texts = [t.replace(".", ",") if re.fullmatch(r"\d\.\d{3}", t) else t for t in texts]
        vals = [_value(t) for t in texts]
        if not vals or any(v is None for v in vals):
            continue  # an unreadable (OCR) value: skip the whole row rather than guess
        mags = sorted(abs(v) for v in vals if v)
        if mags and len(mags) > 1 and mags[0] < 0.01 * mags[len(mags) // 2]:
            continue  # one value is orders of magnitude off: an OCR slip, not data
        header = " ".join(ln.text for ln in lines[max(0, hdr_idx - 14) : hdr_idx])
        dates = _column_dates(lines[max(0, hdr_idx - 14) : hdr_idx], [w.xc for w in toks])
        if dates is None:
            dates = [d for _, d in _dates_in(header)]
        if len(dates) != len(vals) or any(d is None for d in dates):
            continue  # can't map every column to a date: don't guess
        first = dates[0]
        for i, (d, v) in enumerate(zip(dates, vals, strict=True)):
            # Standard layout: the first three columns are quarters (current, previous,
            # same quarter last year); the last is the previous/current fiscal year;
            # anything between is half-year / nine-month year-to-date and is skipped.
            if (
                i == 0
                or i <= 2
                and (
                    (d.month == first.month and d.year == first.year - 1)
                    or (first - d).days in range(88, 95)
                )
            ):
                months = 3
            elif i == len(dates) - 1 and d.month == 3 and re.search(r"(?i)year", header):
                months = 12
            else:
                continue
            out.append(
                ResultPoint(
                    period_end=d,
                    months=months,
                    revenue_raw=v,
                    page=page.page,
                    url=url,
                    filed=filed,
                    current_column=(i == 0),
                )
            )
        break  # one consolidated statement per filing
    return out


def consolidate(
    points: list[ResultPoint], tol: float = 0.01
) -> dict[tuple[dt.date, int], ResultPoint]:
    """One figure per period. When the same period appears in several filings (as the
    current column and later as a comparison), keep it only if the copies agree; prefer
    the filing's own current column. A figure seen only once is kept."""
    by: dict[tuple[dt.date, int], list[ResultPoint]] = {}
    for p in points:
        by.setdefault((p.period_end, p.months), []).append(p)
    out = {}
    for key, ps in by.items():
        vals = [p.revenue_raw for p in ps]
        if max(vals) - min(vals) > tol * max(abs(v) for v in vals):
            continue  # copies disagree (restatement or OCR error): leave it out
        out[key] = next((p for p in ps if p.current_column), ps[0])
    return out
