"""Company-level KPIs (deliveries, orders, revenue, gross margin %) from investor
presentations filed with the exchange, cross-checked across presentations."""

from __future__ import annotations

import json
import re
from collections import defaultdict

from pydantic import BaseModel

from redherring.models import Citation, Company, DocType
from redherring.official import _get
from redherring.parsing.presentation import KpiPoint, parse_presentation
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable

PARSER_VERSION = "2"

_FLOWS = {"deliveries", "orders", "registrations", "revenue"}  # FY = sum of its quarters


class PresentationKpis(BaseModel):
    points: dict[str, KpiPoint]  # "metric/period" -> agreed point
    filings: int = 0  # presentations read
    latest: str | None = None  # filing date of the newest presentation read
    conflicts: list[str] = []

    def get(self, metric: str, period: str) -> KpiPoint | None:
        return self.points.get(f"{metric}/{period}")

    def metrics(self) -> set[str]:
        return {k.split("/")[0] for k in self.points}

    @staticmethod
    def citation(p: KpiPoint) -> Citation:
        when = f", filed {p.filed}" if p.filed else ""
        return Citation(
            source_doc=f"Investor presentation{when} (key metrics table)",
            doc_type=DocType.INVESTOR_PRESENTATION, page=p.page, url=p.url,
        )  # fmt: skip


def agree(points: list[KpiPoint]) -> tuple[dict[str, KpiPoint], list[str]]:
    """One value per (metric, period). Copies must agree (within 0.5%); a fiscal-year flow
    that disagrees is settled by the sum of its four quarters when all are known; anything
    else that disagrees is dropped and reported, never guessed."""
    by: dict[str, list[KpiPoint]] = defaultdict(list)
    for p in points:
        by[f"{p.metric}/{p.period}"].append(p)

    def same(a: float, b: float) -> bool:
        return abs(a - b) <= 0.005 * max(abs(a), abs(b), 1e-9)

    out: dict[str, KpiPoint] = {}
    conflicts: list[str] = []
    pending_fy: dict[str, list[KpiPoint]] = {}
    for key, ps in by.items():
        ps = sorted(ps, key=lambda p: (p.filed is None, p.filed), reverse=True)  # newest first
        if all(same(p.value, ps[0].value) for p in ps):
            out[key] = ps[0]
        else:
            pending_fy[key] = ps
    for key, ps in pending_fy.items():
        metric, period = key.split("/")
        if metric in _FLOWS and period.startswith("FY"):
            qs = [out.get(f"{metric}/Q{i}{period}") for i in range(1, 5)]
            if all(qs):
                total = sum(q.value for q in qs)
                match = next((p for p in ps if same(p.value, total)), None)
                if match:
                    out[key] = match
                    continue
        vals = ", ".join(sorted({f"{p.value:g}" for p in ps}))
        conflicts.append(f"{metric} {period}: presentations disagree ({vals}); not used")
    return out, conflicts


def load_presentation_kpis(
    company: Company, cache: Cache, notes: list[str]
) -> PresentationKpis | None:
    docs, _ = exchange.list_exchange_documents(company, cache)
    docs = [d for d in docs if d.doc_type == DocType.INVESTOR_PRESENTATION and d.url
            and d.url.lower().endswith(".pdf")]  # fmt: skip
    pts: list[KpiPoint] = []
    read = 0
    latest = None
    for d in docs:
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", d.url.rsplit("/", 1)[-1])
        key = f"{name}.v{PARSER_VERSION}.json"
        hit = cache.get(company.name, "presentations_parsed", key)
        if hit:
            parsed = [KpiPoint.model_validate(x) for x in json.loads(hit.path.read_text())]
        else:
            try:
                f = cache.fetch(company.name, "presentations", name, lambda u=d.url: _get(u),
                                url=d.url)  # fmt: skip
            except SourceUnavailable:
                continue
            try:
                parsed = parse_presentation(f.path, url=d.url, filed=d.date)
            except Exception:  # noqa: BLE001 - one unreadable filing must not sink the check
                parsed = []
            cache.put(company.name, "presentations_parsed", key,
                      json.dumps([x.model_dump(mode="json") for x in parsed]).encode())  # fmt: skip
        read += 1
        if d.date and (latest is None or d.date.isoformat() > latest):
            latest = d.date.isoformat()
        pts += parsed
    if not read:
        return None
    agreed, conflicts = agree(pts)
    if conflicts:
        notes.append(
            f"{len(conflicts)} investor-presentation figure(s) differed between filings and "
            f"were not used (e.g. {conflicts[0].split(': ')[0]})."
        )
    return PresentationKpis(points=agreed, filings=read, latest=latest, conflicts=conflicts)
