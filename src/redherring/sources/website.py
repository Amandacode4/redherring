"""Filings from the company's own investor-relations pages.

SEBI's LODR rules (Reg 46/62) require listed companies to publish results, shareholding
patterns, earnings-call transcripts, investor presentations and other disclosures on their
own website. Company sites, unlike NSE/BSE's APIs, answer an honestly identified client
from the cloud, so they are the main source for any company outside the bundled snapshot.

How it works (verified on Swiggy, Ola Electric and Hyundai sites, 2026-11-29):
- The official domain comes from the offer document's cover page (``website_from_text``).
- Starting from the home page and the usual IR paths, follow links on that domain (and its
  subdomains, e.g. ``cdn.olaelectric.com``) whose URL or text is about investors, up to
  ``MAX_PAGES`` pages, two levels deep. Every request goes through ``sources.http``
  (honest User-Agent, per-host rate limit). Nothing outside the company's domain is fetched.
- Every PDF link found is classified by its link text and file name.

Unsure: sites that build their IR pages with JavaScript expose no links in the HTML; we
report that rather than guess. Some sites list documents only for recent years.
"""

from __future__ import annotations

import datetime as dt
import html as htmllib
import json
import re
from urllib.parse import urljoin, urlparse

from redherring.models import Company, DocType, Document
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable, new_client, request

MAX_PAGES = 25
_IR_PATHS = [
    "investor-relations",
    "investors",
    "investor",
    "investor-relation",
    "ir",
    "corporate/investor-relations",
]
_FOLLOW = re.compile(
    r"(?i)invest|financial|result|shareholder|share-holding|shareholding|disclosure|report|"
    r"presentation|transcript|earnings|concall|analyst|quarter|annual|announcement|filing|"
    r"stock-exchange|regulation-46|reg-46|governance|ipo|monitoring"
)
_SKIP = re.compile(
    r"(?i)\.(?:jpg|jpeg|png|gif|svg|zip|xlsx?|docx?|pptx?|mp3|mp4|m4a|wav|ogg|webm|css|js)(?:\?|$)|mailto:|tel:|javascript:"
)
_HREF = re.compile(r"""<a\b[^>]*?href\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_TAGS = re.compile(r"<[^>]+>")
# Registrars, banks, exchanges, regulators: listed on prospectus covers, never the company.
_NOT_COMPANY = re.compile(
    r"(?i)sebi|nseindia|bseindia|linkintime|kfintech|kfin|bigshare|cameo|skylinerta|"
    r"karvy|integrated|mufg|kotak|axis|icici|hdfc|jmfl|jmfinancial|iifl|nuvama|ambit|"
    r"citi|goldman|jpmorgan|morganstanley|bofa|ml-india|sbicaps|equirus|motilal|"
    r"avendus|dam|unistone|pnb|indusind|yes|edelweiss|bank|capital|securities|advisors"
)

_KINDS: list[tuple[DocType, re.Pattern[str]]] = [
    (DocType.CONCALL_TRANSCRIPT, re.compile(r"(?i)transcript|con[- ]?call|earnings[ _-]?call")),
    (DocType.MONITORING_AGENCY_REPORT, re.compile(r"(?i)monitoring[ _-]?agency")),
    (DocType.DEVIATION_STATEMENT, re.compile(r"(?i)deviation|variation")),
    (DocType.SHAREHOLDING_PATTERN, re.compile(r"(?i)share[ _-]?holding[ _-]?pattern|\bshp\b")),
    (DocType.INVESTOR_PRESENTATION, re.compile(r"(?i)presentation|investor[ _-]?deck|\bppt\b")),
    (
        DocType.QUARTERLY_RESULTS,
        re.compile(
            r"(?i)financial[ _-]?results?|quarterly[ _-]?results?|"
            r"\bresults?\b|outcome"
        ),
    ),
    (DocType.PLEDGE_DISCLOSURE, re.compile(r"(?i)pledge|encumbrance")),
]
_QUARTER = re.compile(r"(?i)\bQ([1-4])[\s_-]*(?:FY)?[\s_'-]*(?:20)?(\d{2})\b")
_DATE = re.compile(r"(?<!\d)(\d{2})[._-]?(\d{2})[._-]?(20\d{2})(?!\d)")


def registered_domain(host: str) -> str:
    parts = host.lower().split(".")
    if len(parts) >= 3 and parts[-2] in ("co", "com", "net", "org", "gov") and parts[-1] == "in":
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def website_from_text(text: str, company_name: str) -> str | None:
    """The company's own site ("www.swiggy.com", "www.hyundai.com/in/en") from an offer
    document's cover. Covers also list registrars, banks and lead managers, so: a domain
    sharing a word with the company's name wins; otherwise the first address printed
    before the lead managers / registrar block (the company's contact block comes first)
    that isn't a known intermediary. Never a guess beyond that."""
    words = {
        w
        for w in re.findall(r"[a-z]{3,}", company_name.lower())
        if w not in ("limited", "ltd", "india", "private", "the", "and")
    }
    found = [
        (m.start(), m[1].lower().rstrip("./"))
        for m in re.finditer(
            r"(?i)\b(?:https?://)?(www\.[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/[a-z0-9/_-]*)?)", text
        )
    ]
    hosts = [h for _, h in found]
    # drop addresses cut off by a line break ("www.hyundai.co" before "www.hyundai.com/in/en")
    cands = [(pos, h) for pos, h in found if not any(o != h and o.startswith(h) for o in hosts)]
    stop = re.search(
        r"(?i)book running lead manager|registrar to the (?:offer|issue)|"
        r"global co-?ordinators",
        text,
    )
    first = None
    for pos, h in cands:
        stem = registered_domain(h.split("/")[0]).split(".")[0]
        if _NOT_COMPANY.search(stem):
            continue
        if any(w in stem for w in words) or any(stem in w for w in words if len(stem) >= 4):
            return h
        if first is None and (stop is None or pos < stop.start()):
            first = h
    return first


_NOT_TRANSCRIPT = re.compile(
    r"(?i)audio|invite|invitation|intimation[ _-]for|outcome|schedule|recording|forum|"
    r"conference|group|meet|annou?ncement|investor[ _-]?day"
)


def quarter_label(text: str) -> str | None:
    """'Q2FY27' from a link text or file name ("Earningscall_Q2FY27.pdf", "Q2 FY 2027")."""
    m = _QUARTER.search(text)
    return f"Q{m[1]}FY{m[2]}" if m else None


def classify(text: str) -> DocType | None:
    if (
        _KINDS[0][1].search(text)
        and _NOT_TRANSCRIPT.search(text)
        and not re.search(r"(?i)transcript", text)
    ):
        return None  # call invitations, audio links, "earnings call outcome" letters
    for kind, rx in _KINDS:
        if rx.search(text):
            return kind
    return None


_UPLOAD = re.compile(r"/(20\d\d)/(0[1-9]|1[0-2])/")


def _date_of(text: str, url: str = "") -> dt.date | None:
    for d, m, y in _DATE.findall(text):
        try:
            return dt.date(int(y), int(m), int(d))
        except ValueError:
            continue
    q = _QUARTER.search(text)
    if q:  # a quarter label: date it at the quarter's end
        qn, fy = int(q[1]), 2000 + int(q[2])
        month, year = {1: (6, fy - 1), 2: (9, fy - 1), 3: (12, fy - 1), 4: (3, fy)}[qn]
        return dt.date(year, month, 30 if month in (6, 9) else 31)
    if m := _UPLOAD.search(url):  # e.g. /wp-content/uploads/2026/04/...: when it was posted
        return dt.date(int(m[1]), int(m[2]), 1)
    return None


def parse_links(page_html: str, base: str) -> list[tuple[str, str]]:
    out = []
    for href, inner in _HREF.findall(page_html):
        url = urljoin(base, htmllib.unescape(href.strip()))
        text = re.sub(r"\s+", " ", htmllib.unescape(_TAGS.sub(" ", inner))).strip()
        out.append((url, text))
    return out


def crawl(domain: str, max_pages: int = MAX_PAGES) -> tuple[list[Document], int]:
    """(documents, pages visited) from the company's IR pages."""
    domain, _, base_path = domain.partition("/")
    base_path = base_path.strip("/")
    root = registered_domain(domain)

    def own(url: str) -> bool:
        host = urlparse(url).hostname or ""
        return host == root or host.endswith("." + root)

    base = f"https://{domain}/" + (base_path + "/" if base_path else "")
    start = [base] + [base + p for p in _IR_PATHS]
    queue: list[tuple[str, int]] = [(u, 0) for u in start]
    seen: set[str] = set()
    pdfs: dict[str, str] = {}
    visited = 0
    with new_client() as client:
        while queue and visited < max_pages:
            url, depth = queue.pop(0)
            key = url.split("#")[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            try:
                r = request(client, "GET", url)
            except SourceUnavailable:
                continue
            if "html" not in r.headers.get("content-type", ""):
                continue
            visited += 1
            for link, text in parse_links(r.text, str(r.url)):
                if not own(link) or _SKIP.search(link):
                    continue
                if re.search(r"(?i)\.pdf(?:\?|$)", link):
                    pdfs.setdefault(link, text)
                elif depth < 2 and _FOLLOW.search(link + " " + text):
                    queue.append((link, depth + 1))
    docs = []
    for link, text in pdfs.items():
        name = link.rsplit("/", 1)[-1]
        label = f"{text} {name}".strip()
        kind = classify(label)
        if kind is None:
            continue
        docs.append(
            Document(
                doc_type=kind,
                title=(text or name)[:200],
                date=_date_of(label, link),
                url=link,
                source="company website",
            )
        )
    return docs, visited


def website_documents(
    company: Company, domain: str | None, cache: Cache | None = None
) -> tuple[list[Document], list[str]]:
    """Documents from the company's site (cached for a day)."""
    if not domain:
        return [], ["Company website not known (not found on the offer document's cover)."]
    cache = cache or Cache()

    def _crawl() -> bytes:
        docs, visited = crawl(domain)
        return json.dumps(
            {"visited": visited, "docs": [d.model_dump(mode="json") for d in docs]}
        ).encode()

    try:
        hit = cache.fetch(
            company.name,
            "website",
            "documents." + re.sub(r"[^a-z0-9]+", "-", domain.lower()) + ".json",
            _crawl,
            url=f"https://{domain}/",
            max_age=dt.timedelta(days=7),
            live_first=False,  # a recent crawl in the snapshot is good enough
        )
    except SourceUnavailable as e:
        return [], [f"Company website {domain} unreachable ({e})."]
    data = json.loads(hit.path.read_text())
    docs = [Document.model_validate(d) for d in data["docs"]]
    note = (
        f"Company website {domain}: {len(docs)} filing(s) found on "
        f"{data['visited']} investor page(s)."
    )
    if not docs:
        note += " Its investor pages may be built with JavaScript, which we don't run."
    return docs, [note]
