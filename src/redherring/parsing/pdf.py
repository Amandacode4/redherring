"""PDF text extraction with a page map, plus a generic section splitter.

Page numbers: we keep both the 1-based PDF page index (what a PDF viewer jumps to) and the
printed page label when we can detect it. In DRHPs/RHPs the printed number usually differs
from the PDF index because of cover pages and roman-numbered front matter, so citations
should show both.
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf
from pydantic import BaseModel, Field

# Pages with fewer extractable characters than this are probably scanned images.
_MIN_TEXT_CHARS = 20
_WS = re.compile(r"\s+")
# Zero-width characters some filers' PDFs contain (e.g. "Moderator:\u200b").
_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
# A TOC line: heading text followed by dot leaders and/or a trailing page number.
_TOC_LINE = re.compile(r"^.{3,}?(?:\.{3,}|\s{2,}|\t)\s*\d{1,4}\s*$")


class PageText(BaseModel):
    page: int = Field(description="1-based PDF page index")
    label: str | None = Field(default=None, description="Printed page number, if detected")
    text: str

    @property
    def lines(self) -> list[str]:
        return [ln.strip() for ln in self.text.splitlines() if ln.strip()]


class ParsedPdf(BaseModel):
    path: str
    pages: list[PageText]
    empty_pages: list[int] = Field(
        default_factory=list, description="Pages with no extractable text (likely scanned)"
    )

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def page(self, n: int) -> PageText:
        return self.pages[n - 1]

    def text_range(self, start: int, end: int) -> str:
        """Text of pages start..end inclusive (1-based)."""
        return "\n".join(p.text for p in self.pages[start - 1 : end])

    def search(self, pattern: str, flags: int = re.IGNORECASE) -> list[tuple[int, str]]:
        """Return (page, matching line) for every line matching a regex."""
        rx = re.compile(pattern, flags)
        return [(p.page, ln) for p in self.pages for ln in p.lines if rx.search(ln)]


class Section(BaseModel):
    name: str
    heading: str = Field(description="Heading text as it appeared in the PDF")
    start_page: int
    end_page: int


def _detect_label(page: pymupdf.Page, lines: list[str]) -> str | None:
    label = page.get_label()
    if label:
        return label
    # Heuristic: DRHP pages usually end (or start) with a bare page number line.
    for candidate in (lines[-1:], lines[:1]):
        if candidate and re.fullmatch(r"\d{1,4}", candidate[0]):
            return candidate[0]
    return None


def extract_pages(path: str | Path) -> ParsedPdf:
    """Extract text from every page of a PDF, preserving the page map."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")
    pages: list[PageText] = []
    empty: list[int] = []
    with pymupdf.open(path) as doc:
        for i, page in enumerate(doc, start=1):
            text = _ZERO_WIDTH.sub("", page.get_text("text", sort=True))
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            if len(text.strip()) < _MIN_TEXT_CHARS:
                empty.append(i)
            pages.append(PageText(page=i, label=_detect_label(page, lines), text=text))
    return ParsedPdf(path=str(path), pages=pages, empty_pages=empty)


def _norm(s: str) -> str:
    return _WS.sub(" ", s).strip().upper()


def is_toc_page(page: PageText, min_toc_lines: int = 5) -> bool:
    """A page is treated as table of contents if it says so or has many 'heading ... 123' lines."""
    head = " ".join(page.lines[:5]).upper()
    if "TABLE OF CONTENTS" in head or re.search(r"\bCONTENTS\b", head):
        return True
    return sum(1 for ln in page.lines if _TOC_LINE.match(ln)) >= min_toc_lines


def _heading_matches(line: str, patterns: list[re.Pattern[str]], uppercase_only: bool) -> bool:
    if uppercase_only and line != line.upper():
        return False
    return any(p.fullmatch(_norm(line)) for p in patterns)


def split_sections(
    pdf: ParsedPdf,
    headings: dict[str, list[str]],
    uppercase_only: bool = False,
) -> dict[str, Section]:
    """Locate sections by standalone heading lines.

    Args:
        pdf: Parsed document.
        headings: section name -> list of regexes for the heading line (matched against the
            whole line, upper-cased, whitespace-collapsed). An optional "SECTION X:" style
            prefix is allowed automatically.
        uppercase_only: Only accept heading lines printed in capitals. Offer documents print
            section headings in caps, while the "Offer Document Summary" near the front
            repeats the same titles in mixed case as sub-headings.

    The first non-TOC page whose line fully matches a heading marks the section start. Each
    section ends on the page before the next located section starts (or the last page).
    Sections whose heading is not found are omitted, so callers can report them as missing.
    """
    prefix = r"(?:SECTION\s+[IVXLC\d]+\s*[:\-–—.]?\s*)?"
    compiled = {name: [re.compile(prefix + pat) for pat in pats] for name, pats in headings.items()}
    starts: dict[str, tuple[int, str]] = {}
    for page in pdf.pages:
        if is_toc_page(page):
            continue
        for line in page.lines:
            for name, pats in compiled.items():
                if name not in starts and _heading_matches(line, pats, uppercase_only):
                    starts[name] = (page.page, line)

    ordered = sorted(starts.items(), key=lambda kv: kv[1][0])
    sections: dict[str, Section] = {}
    for i, (name, (start, heading)) in enumerate(ordered):
        nxt = next((s for _, (s, _) in ordered[i + 1 :] if s > start), None)
        end = (nxt - 1) if nxt else pdf.page_count
        sections[name] = Section(name=name, heading=heading, start_page=start, end_page=end)
    return sections
