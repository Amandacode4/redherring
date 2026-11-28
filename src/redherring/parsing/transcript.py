"""Parse an earnings-call transcript PDF into speaker turns.

Format seen in NSE filings (verified on Ola, Hyundai, ideaForge, DOMS, 2024-2026): a cover
letter, then a title page with "Q1 FY27 Earnings Conference Call", the call date and a
"Management:" block, then turns written as "Speaker Name:  text". Repeated page headers
and "Page x of y" footers are removed.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field

from redherring.parsing.pdf import ParsedPdf, extract_pages

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_DATE = re.compile(rf"({MONTHS})\s+(\d{{1,2}}),?\s+(\d{{4}})", re.I)
_QTR = re.compile(r"\bQ\s*([1-4])\s*(?:&|and)?\s*[-' ]?\s*(?:FY|F\.Y\.)\s*'?\s*(\d{2,4})\b", re.I)
_QTR_ENDED = re.compile(
    rf"(?:quarter|three months)[^.]{{0,40}}?ended\s+(?:on\s+)?"
    rf"(?:\d{{1,2}}(?:st|nd|rd|th)?\s+)?({MONTHS})(?:\s+\d{{1,2}},?)?\s+(\d{{4}})",
    re.I,
)
_SPEAKER = re.compile(r"^([A-Z][A-Za-z.'’\- ]{1,48}?)\s*(?::\s*[−–-]?|[–-])(?:\s+(\S.*))?$")
_GENERIC_MGMT = {"management", "company", "company representative", "management team"}
_BULLET = re.compile(r"^[\-−–•▪·*]+\s+")
_TITLE_WORDS = {"mr", "ms", "mrs", "dr", "shri"}
_NOT_SPEAKERS = re.compile(
    r"(?i)^(note|subject|address|date|place|encl|page|cin|website|email|tel|phone|registered|"
    r"ref|re|disclaimer|source|safe harbor)\b"
)


class Turn(BaseModel):
    speaker: str
    role: str = Field(description="'management', 'analyst' or 'moderator'")
    text: str
    page: int


class Transcript(BaseModel):
    quarter: str | None = Field(default=None, description="Fiscal quarter, e.g. 'Q1FY27'")
    call_date: dt.date | None = None
    management: list[str] = Field(default_factory=list)
    turns: list[Turn] = Field(default_factory=list)
    source_path: str
    url: str | None = None

    def management_text(self) -> str:
        return "\n".join(t.text for t in self.turns if t.role == "management")


def fiscal_quarter(d: dt.date) -> str:
    """Indian fiscal quarter of a date: April-June = Q1 of the FY ending next March."""
    fy = d.year + 1 if d.month >= 4 else d.year
    q = {4: 1, 5: 1, 6: 1, 7: 2, 8: 2, 9: 2, 10: 3, 11: 3, 12: 3, 1: 4, 2: 4, 3: 4}[d.month]
    return f"Q{q}FY{fy % 100:02d}"


def quarter_end(quarter: str) -> dt.date:
    m = re.fullmatch(r"Q([1-4])FY(\d{2})", quarter)
    if not m:
        raise ValueError(quarter)
    q, fy = int(m[1]), 2000 + int(m[2])
    month = {1: 6, 2: 9, 3: 12, 4: 3}[q]
    year = fy if q == 4 else fy - 1
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    return nxt - dt.timedelta(days=1)


def _parse_date(m: re.Match[str]) -> dt.date | None:
    try:
        return dt.datetime.strptime(f"{m[1]} {m[2]} {m[3]}", "%B %d %Y").date()
    except ValueError:
        return None


def _norm_name(s: str) -> str:
    words = [w for w in re.split(r"[\s.]+", s) if w and w.lower() not in _TITLE_WORDS]
    return " ".join(words).strip()


def _same_person(a: str, b: str) -> bool:
    """'Deepak' vs 'Deepak Rastogi', 'Unsoo Kim' vs 'Kim Unsoo': share a 4+ letter token."""
    ta = {w for w in a.split() if len(w) >= 4}
    return bool(ta & {w for w in b.split() if len(w) >= 4})


def linked_transcript_url(path: str | Path) -> str | None:
    """Some companies file only a cover letter that links to the transcript on their site."""
    pdf = extract_pages(path)
    if pdf.page_count > 3:
        return None
    text = re.sub(r"-\s*\n\s*", "-", pdf.text_range(1, pdf.page_count))  # re-join wrapped URLs
    text = re.sub(r"/\s*\n\s*", "/", text)
    m = re.search(r"https?://\S+?\.pdf", text, re.I)
    return m[0] if m else None


def website_reference(path: str | Path) -> str | None:
    """URL of a company web page named in a cover letter (when no PDF link is given)."""
    pdf = extract_pages(path)
    if pdf.page_count > 3:
        return None
    text = re.sub(r"-\s*\n\s*", "-", pdf.text_range(1, pdf.page_count))
    m = re.search(r"(?:https?://|www\.)[^\s,;]+", text)
    return m[0].rstrip(".") if m else None


def _boilerplate(pdf: ParsedPdf) -> set[str]:
    """Running headers/footers: lines in the top or bottom 3 lines of many pages.

    Speaker labels ("Moderator:") also repeat on most pages, so lines ending in a colon are
    never treated as boilerplate.
    """
    counts: Counter[str] = Counter()
    for p in pdf.pages:
        edge = p.lines[:3] + p.lines[-3:]
        counts.update(ln for ln in set(edge) if not ln.rstrip("−").rstrip().endswith(":"))
    return {ln for ln, c in counts.items() if c >= max(3, pdf.page_count // 2)}


def parse_transcript(
    path: str | Path, url: str | None = None, announced: dt.date | None = None
) -> Transcript:
    pdf = extract_pages(path)
    head = pdf.text_range(1, min(4, pdf.page_count))

    call_date = None
    held = re.search(rf"held on\s+(?:\w+,\s+)?(({MONTHS})\s+\d{{1,2}},?\s+\d{{4}})", head, re.I)
    if held and (m := _DATE.search(held[1])):
        call_date = _parse_date(m)
    if call_date is None:
        for m in _DATE.finditer(head):
            before = head[max(0, m.start() - 25) : m.start()].lower()
            if "ended" in before or "ending" in before or "dated" in before:
                continue  # period-end or letter references, not the call
            d = _parse_date(m)
            if d and (announced is None or d <= announced):
                call_date = d
                break

    quarter = None
    found = Counter(f"Q{m[1]}FY{int(m[2]) % 100:02d}" for m in _QTR.finditer(head))
    # "quarter ended September 30, 2026" also votes; it's what the filing letter states.
    for m in _QTR_ENDED.finditer(head):
        end = dt.datetime.strptime(f"{m[1]} 28 {m[2]}", "%B %d %Y").date()
        found[fiscal_quarter(end)] += 1
    if found:
        top = max(found.values())
        best = [q for q, c in found.items() if c == top]
        ref = call_date or announced
        if len(best) > 1 and ref:
            expect = fiscal_quarter(ref - dt.timedelta(days=45))
            best.sort(key=lambda q: q != expect)
        quarter = best[0]
    elif m := _QTR_ENDED.search(head):
        end = dt.datetime.strptime(f"{m[1]} 28 {m[2]}", "%B %d %Y").date()
        quarter = fiscal_quarter(end)
    elif call_date or announced:
        # Calls happen within ~2 months of quarter end: use the quarter before the call.
        quarter = fiscal_quarter((call_date or announced) - dt.timedelta(days=45))

    # Management names from the title page block ("Management: Mr. X – CEO ...").
    management: list[str] = []
    blk = re.search(r"(?is)management\s*:?\s*(.{0,1500}?)(?:moderator\b|page \d+ of)", head)
    if blk:
        rx = r"(?i)\b(?:Mr|Ms|Mrs|Dr|Shri)\.?\s+([A-Z][A-Za-z.'\- ]{2,40}?)\s*[–—,\-]"
        for m in re.finditer(rx, blk[1]):
            management.append(_norm_name(m[1]).title())

    skip = _boilerplate(pdf)
    turns: list[Turn] = []
    started = False
    for page in pdf.pages:
        for ln in page.lines:
            if ln in skip or re.fullmatch(r"(?i)page \d+ of \d+|\d+", ln):
                continue
            ln = ln.rstrip("−").rstrip()  # some PDFs end every line with U+2212
            # Some filers prefix every line with a bullet ("-  Moderator:", "−  text").
            ln = _BULLET.sub("", ln)
            if not ln:
                continue
            m = _SPEAKER.match(ln)
            if m and m[2] is None and not ln.rstrip().endswith((":", ":−")) and ":" not in ln:
                m = None  # "Name -" alone is not a speaker label; "Name:" alone is
            name = _norm_name(m[1]) if m else ""
            is_speaker = bool(
                m
                and not _NOT_SPEAKERS.match(m[1])
                and 1 <= len(name.split()) <= 5
                and (started or name.lower() == "moderator")
            )
            if is_speaker:
                started = True
                text = (m[2] or "").strip()
                # "Mr. X - Chairman and Managing Director, Acme Limited:" is all label.
                if text.endswith(":") and len(text) < 140 and not re.search(r"[.?!]\s", text):
                    text = ""
                turns.append(Turn(speaker=name, role="", text=text, page=page.page))
            elif started and turns:
                turns[-1].text += " " + ln

    mgmt_keys = {n.lower() for n in management}
    words: Counter[str] = Counter()
    for t in turns:
        words[t.speaker] += len(t.text.split())
    for t in turns:
        low = t.speaker.lower()
        if low == "moderator" or low.startswith("moderator "):
            t.role = "moderator"
        elif low in _GENERIC_MGMT:
            t.role = "management"  # transcripts that label answers just "Management:"
        elif any(low == k or low in k or k in low or _same_person(low, k) for k in mgmt_keys):
            t.role = "management"
        else:
            t.role = "analyst"
    if not mgmt_keys and turns:
        # No management block found: the speaker with the most words is management.
        top = words.most_common(1)[0][0]
        for t in turns:
            if t.speaker == top:
                t.role = "management"
    return Transcript(
        quarter=quarter,
        call_date=call_date,
        management=management,
        turns=turns,
        source_path=str(path),
        url=url,
    )
