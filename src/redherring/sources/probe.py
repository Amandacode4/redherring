"""Which public sources answer from this host? Used by the hidden /diagnostics endpoint.

Each probe makes one or two plain GET requests with RedHerring's honest User-Agent, the
same way the real fetchers do (no proxies, no spoofing). A source "works" if it returns
HTTP 200 with the expected kind of content (JSON / PDF / HTML that isn't a block page).
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import httpx

from redherring.sources.http import USER_AGENT

# (name, url, expected content: "json" | "pdf" | "html" | "csv", warm-up page or None)
PROBES: list[tuple[str, str, str, str | None]] = [
    (
        "sebi_listing",
        "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11",
        "html",
        None,
    ),
    ("nse_home", "https://www.nseindia.com/", "html", None),
    (
        "nse_announcements_api",
        "https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=OLAELEC",
        "json",
        "https://www.nseindia.com/",
    ),
    (
        "nse_archives_equity_list",
        "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
        "csv",
        None,
    ),
    (
        "nse_archives_pdf",
        "https://nsearchives.nseindia.com/corporate/OLAELECTRIC_16122025204623_OEM_Intimation.pdf",
        "pdf",
        None,
    ),
    ("bse_home", "https://www.bseindia.com/", "html", None),
    (
        "bse_api_announcements",
        "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=1&strCat=-1&strPrevDate=20251201&strScrip=544225&strSearch=P&strToDate=20251231&strType=C&subcategory=-1",
        "json",
        None,
    ),
    (
        "bse_api_company_header",
        "https://api.bseindia.com/BseIndiaAPI/api/ComHeadernew/w?quotetype=EQ&scripcode=544225&seriesid=",
        "json",
        None,
    ),
    (
        "bse_api_scrip_search",
        "https://api.bseindia.com/Msource/1D/getQouteSearch.aspx?Type=EQ&text=ola%20electric&flag=site",
        "html",
        None,
    ),
    ("bse_attach_pdf", "https://www.bseindia.com/xml-data/corpfiling/AttachLive/", "html", None),
    ("company_site_ola", "https://www.olaelectric.com/investor-relations", "html", None),
    ("company_site_hyundai", "https://www.hyundai.com/in/en/investor-relations", "html", None),
]

_BLOCK = ("Access Denied", "Request Rejected", "Unauthorized Request Blocked", "captcha")


def _one(name: str, url: str, kind: str, warm: str | None) -> dict:
    t = time.perf_counter()
    try:
        with httpx.Client(
            headers={"User-Agent": USER_AGENT}, timeout=20, follow_redirects=True
        ) as c:
            if warm:
                c.get(warm)
            r = c.get(url)
        body = r.content[:4000]
        text = body.decode("utf-8", "ignore")
        ok = r.status_code == 200 and not any(b in text for b in _BLOCK)
        if ok and kind == "json":
            ok = text.lstrip()[:1] in "[{"
        if ok and kind == "pdf":
            ok = body.startswith(b"%PDF")
        return {
            "source": name,
            "ok": ok,
            "status": r.status_code,
            "ms": round(1000 * (time.perf_counter() - t)),
            "sample": text[:120].replace("\n", " "),
        }
    except httpx.HTTPError as e:
        return {
            "source": name,
            "ok": False,
            "status": None,
            "ms": round(1000 * (time.perf_counter() - t)),
            "sample": f"{type(e).__name__}: {e}"[:120],
        }


def run_probes() -> list[dict]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lambda p: _one(*p), PROBES))
