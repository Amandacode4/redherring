"""Services behind the concall tools: promises, promise checks, tone drift, say vs do."""

from __future__ import annotations

import datetime as dt
from collections import Counter

from redherring import lookup
from redherring.analysis import promises as P
from redherring.analysis.say_vs_do import (
    ShareholdingPoint,
    announcement_actions,
    attach_sale_evidence,
    find_contradictions,
    is_sale_statement,
    stake_actions,
)
from redherring.analysis.tone import tone_by_quarter, trend_summary
from redherring.models import (
    Company,
    PromiseLedger,
    PromiseScorecard,
    PromiseStatus,
    ResponseStatus,
    SayVsDo,
    ToneDrift,
)
from redherring.parsing.transcript import Transcript
from redherring.sources import exchange
from redherring.sources.cache import Cache
from redherring.sources.http import SourceUnavailable
from redherring.sources.transcripts import load_transcripts_with_coverage

METHOD_NOTE = (
    "Promises are extracted by pattern (forward-looking management sentence + metric + "
    "quantified target), not by a model. Read the quotes; some will be loose."
)


def _resolve(query: str, cache: Cache) -> tuple[Company | None, list[str]]:
    found = lookup.find_company(query, cache=cache)
    return found.company, [n for n in found.notes if "unavailable" in n or "failed" in n]


def _transcripts(
    query: str, quarters: int | None, cache: Cache
) -> tuple[Company | None, list[Transcript], list[str]]:
    company, notes = _resolve(query, cache)
    if company is None:
        return None, [], notes or [f"No company matches {query!r}."]
    from redherring.prospectus import ensure_website

    ensure_website(company, cache)  # its IR pages are a source of transcripts
    ts, tnotes, coverage = load_transcripts_with_coverage(company, quarters, cache)
    out = _Notes(notes + tnotes)
    out.missing = sum(c.status in ("failed", "website_only") for c in coverage)
    return company, ts, out


class _Notes(list):
    """Notes plus how many listed transcripts couldn't be analysed."""

    missing: int = 0


def _status(ts: list[Transcript], notes: list[str]) -> ResponseStatus:
    """OK unless part of the output is genuinely missing: here, a transcript the exchange
    lists that couldn't be analysed (failed, or only on the company's website). Falling
    back to cached or bundled data is not partial; the notes say so."""
    if not ts:
        return ResponseStatus.NOT_FOUND
    return ResponseStatus.PARTIAL if getattr(notes, "missing", 0) else ResponseStatus.OK


def extract_promises(query: str, quarters: int = 8, cache: Cache | None = None) -> PromiseLedger:
    cache = cache or Cache()
    company, ts, notes = _transcripts(query, quarters, cache)
    if company is None:
        return PromiseLedger(status=ResponseStatus.NOT_FOUND, notes=notes)
    ledger = P.extract_promises(company.name, ts)
    return PromiseLedger(
        status=_status(ts, notes),
        company=company,
        quarters=[t.quarter or "?" for t in ts],
        promises=ledger,
        notes=notes + [METHOD_NOTE],
    )


from redherring.presentations import load_presentation_kpis  # noqa: E402


def check_promises(
    query: str,
    quarters: int | None = None,
    cache: Cache | None = None,
    today: dt.date | None = None,
) -> PromiseScorecard:
    cache = cache or Cache()
    today = today or dt.date.today()
    company, ts, notes = _transcripts(query, quarters, cache)
    if company is None:
        return PromiseScorecard(status=ResponseStatus.NOT_FOUND, notes=notes)
    official = _official(company, cache, notes)
    kpis = load_presentation_kpis(company, cache, notes)
    checks = [
        P.check_promise(p, company.name, ts, today, official, kpis)
        for p in P.extract_promises(company.name, ts)
    ]
    counts = Counter(c.status for c in checks)
    order = {
        PromiseStatus.MISSED: 0,
        PromiseStatus.DROPPED: 1,
        PromiseStatus.UNVERIFIED: 2,
        PromiseStatus.KEPT: 3,
        PromiseStatus.PENDING: 4,
    }
    checks.sort(key=lambda c: order[c.status])
    return PromiseScorecard(
        status=_status(ts, notes),
        company=company,
        checks=checks,
        counts={s: counts.get(s, 0) for s in PromiseStatus},
        notes=notes
        + [
            METHOD_NOTE,
            "Kept/missed: company-level revenue promises are checked against official "
            "consolidated results; deliveries, orders and gross margin against the key-"
            "metrics tables in the company's investor presentations; everything else against "
            "numbers management stated on later calls. Comparisons are computed in code. "
            "'Unverified' lists every source checked.",
        ],
    )


def tone_drift(query: str, quarters: int | None = None, cache: Cache | None = None) -> ToneDrift:
    cache = cache or Cache()
    company, ts, notes = _transcripts(query, quarters, cache)
    if company is None:
        return ToneDrift(status=ResponseStatus.NOT_FOUND, notes=notes)
    q = tone_by_quarter(company.name, ts)
    scored = {x.quarter for x in q}
    for t in ts:
        if t.quarter not in scored:
            notes.append(f"{t.quarter}: too little management speech to score (under 300 words).")
    return ToneDrift(
        status=_status(ts, notes),
        company=company,
        quarters=q,
        trend=trend_summary(q),
        notes=notes
        + [
            "Cautious-language index: weighted hedges per 1,000 words of management speech. "
            "Keyword-based; read the example sentences.",
        ],
    )


def _filing_texts(company: Company, docs: list, cache: Cache) -> dict[str, str]:
    """Text of pledge / insider filings (cached), so their stated purpose can be quoted."""
    import re

    from redherring.models import DocType
    from redherring.parsing.pdf import extract_pages
    from redherring.sources.http import new_client, request

    out: dict[str, str] = {}
    for d in docs:
        if d.doc_type != DocType.PLEDGE_DISCLOSURE or not d.url:
            continue  # only pledge filings are quoted (for their stated purpose)
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", d.url.rsplit("/", 1)[-1])
        if hit := cache.get(company.name, "insider_texts", name + ".txt"):
            out[d.url] = hit.path.read_text()
            continue

        def _get(u: str = d.url) -> bytes:
            with new_client() as c:
                return request(c, "GET", u).content

        try:
            f = cache.fetch(company.name, "insider_filings", name, _get, url=d.url)
            out[d.url] = extract_pages(f.path).text_range(1, 5)
            cache.put(company.name, "insider_texts", name + ".txt", out[d.url].encode(), url=d.url)
        except Exception:  # noqa: BLE001 - a missing filing just means no quoted purpose
            continue
    return out


def _doc_text(company: Company, url: str, cache: Cache) -> str | None:
    """Text of an exchange filing (first pages), cached as insider_texts/<name>.txt."""
    import re

    from redherring.parsing.pdf import extract_pages
    from redherring.sources.http import new_client, request

    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", url.rsplit("/", 1)[-1])
    if hit := cache.get(company.name, "insider_texts", name + ".txt"):
        return hit.path.read_text()
    if not url.lower().endswith(".pdf"):
        return None

    def _get() -> bytes:
        with new_client() as c:
            return request(c, "GET", url).content

    try:
        f = cache.fetch(company.name, "insider_filings", name, _get, url=url)
        text = extract_pages(f.path).text_range(1, 4)
    except Exception:  # noqa: BLE001 - a missing filing just means no quoted reason
        return None
    cache.put(company.name, "insider_texts", name + ".txt", text.encode(), url=url)
    return text


def _official(company: Company, cache: Cache, notes: list[str]):  # noqa: ANN202
    """Official consolidated revenue (₹ crore) by period, calibrated against the prospectus."""
    from redherring.official import load_official_revenue
    from redherring.prospectus import load_prospectus

    try:
        found = lookup.find_company(company.nse_symbol or company.name, cache=cache)
        data, _, _ = load_prospectus(company, found.documents, None, cache)
    except Exception:  # noqa: BLE001 - without a prospectus we just skip calibration
        data = None
    fy = {}
    if data and "revenue" in data.financials.items:
        it = data.financials.items["revenue"]
        fy = {f"FY{lbl[2:]}": v for lbl, v in it.values.items() if lbl.startswith("FY") and v}
    return load_official_revenue(company, cache, fy, notes)


def say_vs_do(query: str, quarters: int | None = None, cache: Cache | None = None) -> SayVsDo:
    cache = cache or Cache()
    company, ts, notes = _transcripts(query, quarters, cache)
    if company is None:
        return SayVsDo(status=ResponseStatus.NOT_FOUND, notes=notes)
    actions = []
    no_promoter = False
    n_points = 0
    if company.nse_symbol:
        try:
            rows, note = exchange.fetch_shareholding(company.nse_symbol, cache)
            if note:
                notes.append(note)
            exchange.shareholding_counts(company.nse_symbol, rows, cache)
            pts = [ShareholdingPoint(**r) for r in rows]
            n_points = len(pts)
            no_promoter = bool(pts) and all(p.promoter_pct == 0 for p in pts)
            if no_promoter:
                notes.append(
                    "Not applicable: the company has no promoter group (its shareholding filings "
                    "show 0% held by promoters), so there's no promoter selling or pledging to "
                    "check."
                )
            stakes = stake_actions(pts, company.nse_symbol)
            raw = exchange.raw_announcements(company.nse_symbol, cache)
            for a in stakes:
                if a.sold_pct is None or a.sold_pct < 0.05 or a.since is None:
                    continue
                end = a.date + dt.timedelta(days=15)
                deals, note = exchange.fetch_deals(company.nse_symbol, a.since, a.date, cache)
                if note:
                    notes.append(note)
                stmts = [d for d in raw if d.date and a.since < d.date <= end
                         and is_sale_statement(d.title) and d.url]  # fmt: skip
                texts = [(d, t) for d in stmts if (t := _doc_text(company, d.url, cache))]
                attach_sale_evidence(a, deals, texts)
            actions += stakes
        except SourceUnavailable as e:
            notes.append(f"Shareholding history unavailable ({e}).")
        docs, _ = exchange.list_exchange_documents(company, cache)
        actions += announcement_actions(docs, _filing_texts(company, docs, cache))
        allotments = [
            d
            for d in exchange.raw_announcements(company.nse_symbol, cache)
            if "allotment" in d.title.lower()
        ]
    else:
        allotments = []
        notes.append("No NSE symbol: insider actions not available.")
    if not no_promoter:
        from redherring.prospectus import prospectus_facts

        facts = prospectus_facts(company, cache)
        if facts is not None and facts.no_promoter:
            no_promoter = True
            notes.append(
                "Not applicable: the prospectus says the company has no identifiable promoter "
                "(no founder or parent in control), so there's no promoter selling or pledging "
                "to check."
            )
    contradictions = find_contradictions(company.name, ts, actions, allotments)
    if not contradictions:
        notes.append(
            "None found: no confident management statement within 90 days of a "
            "promoter stake fall, pledge or sale disclosure."
        )
    return SayVsDo(
        status=_status(ts, notes),
        company=company,
        contradictions=contradictions,
        actions_reviewed=len(actions),
        no_promoter=no_promoter,
        shareholding_points=n_points,
        notes=notes
        + [
            "Promoter stake falls come from quarterly shareholding filings; they "
            "can be dilution, not selling. Pledges are borrowing, not sales."
        ],
    )
