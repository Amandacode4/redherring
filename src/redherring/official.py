"""Official consolidated revenue by period, from quarterly results filings, in ₹ crore."""

from __future__ import annotations

import datetime as dt
import json
import math
import re

from pydantic import BaseModel

from redherring.models import Citation, Company, DocType
from redherring.parsing.results import ResultPoint, consolidate, parse_results
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable, new_client, request

PARSER_VERSION = "5"


class OfficialRevenue(BaseModel):
    """Consolidated revenue from operations, ₹ crore, keyed by (period end, months)."""

    points: dict[str, ResultPoint]  # key "YYYY-MM-DD/3" or "/12"
    unit_to_crore: float

    @staticmethod
    def key(end: dt.date, months: int) -> str:
        return f"{end.isoformat()}/{months}"

    def revenue(self, end: dt.date, months: int) -> tuple[float, ResultPoint] | None:
        p = self.points.get(self.key(end, months))
        return (round(p.revenue_raw * self.unit_to_crore, 2), p) if p else None

    def citation(self, p: ResultPoint) -> Citation:
        label = "year" if p.months == 12 else "quarter"
        return Citation(
            source_doc=f"Quarterly results (consolidated), {label} ended {p.period_end}",
            doc_type=DocType.QUARTERLY_RESULTS, page=p.page, url=p.url,
        )  # fmt: skip


def _get(url: str) -> bytes:
    with new_client() as c:
        r = request(c, "GET", url)
    if not r.content.startswith(b"%PDF"):
        raise SourceUnavailable(f"{url} did not return a PDF")
    return r.content


def load_official_revenue(
    company: Company,
    cache: Cache,
    prospectus_fy_revenue: dict[str, float] | None,
    notes: list[str],
) -> OfficialRevenue | None:
    """Parse all results filings, cross-check copies, and convert to ₹ crore.

    The unit (₹ crore / lakh / million) is fixed by matching a fiscal year that appears in
    both the results and the prospectus; failing that, by magnitude against the
    prospectus's latest revenue.
    """
    docs, _ = exchange.list_exchange_documents(company, cache)
    docs = [d for d in docs if d.doc_type == DocType.QUARTERLY_RESULTS and d.url
            and d.url.lower().endswith(".pdf")]  # fmt: skip
    pts: list[ResultPoint] = []
    for d in docs:
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", d.url.rsplit("/", 1)[-1])
        key = f"{name}.v{PARSER_VERSION}.json"
        hit = cache.get(company.name, "results_parsed", key)
        if hit:  # parsed before (or bundled): no download needed
            pts += [ResultPoint.model_validate(x) for x in json.loads(hit.path.read_text())]
            continue
        try:
            f = cache.fetch(company.name, "results", name, lambda u=d.url: _get(u), url=d.url)
        except SourceUnavailable:
            continue
        try:
            parsed = parse_results(f.path, url=d.url, filed=d.date)
        except Exception:  # noqa: BLE001 - one unreadable filing must not sink the check
            parsed = []
        cache.put(company.name, "results_parsed", key,
                  json.dumps([x.model_dump(mode="json") for x in parsed]).encode())  # fmt: skip
        pts += parsed
    if not pts:
        notes.append("No readable consolidated results filings (some are scanned images).")
        return None
    merged = consolidate(pts)
    fy_raw = {f"FY{k[0].year}": v.revenue_raw for k, v in merged.items() if k[1] == 12}
    k = None
    for fy, crore in (prospectus_fy_revenue or {}).items():
        if fy in fy_raw and crore:
            ratio = crore / fy_raw[fy]
            k = next((c for c in (1, 0.1, 0.01, 0.001) if abs(ratio / c - 1) <= 0.02), None)
            if k:
                break
    if k is None and prospectus_fy_revenue and fy_raw:
        latest_p = prospectus_fy_revenue[max(prospectus_fy_revenue)]
        latest_r = fy_raw[max(fy_raw)]
        k = min(
            (1, 0.1, 0.01, 0.001), key=lambda c: abs(math.log(max(latest_r * c, 1e-9) / latest_p))
        )
    if k is None:
        notes.append("Results units couldn't be calibrated against the prospectus; not used.")
        return None
    return OfficialRevenue(
        points={OfficialRevenue.key(e, m): p for (e, m), p in merged.items()}, unit_to_crore=k
    )
