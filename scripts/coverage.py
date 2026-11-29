"""Run every tool on well-known listed companies outside the demo set and record what
worked: documents found per source, time taken, flags, errors.

    uv run python scripts/coverage.py                # all companies
    uv run python scripts/coverage.py SWIGGY PAYTM   # some

Writes data/coverage/results.json (summarised in docs/coverage.md).
"""

from __future__ import annotations

import json
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

from redherring import concalls, ipo_money, lookup, prospectus
from redherring.report_card import company_report_card
from redherring.sources import exchange
from redherring.sources.cache import Cache

COMPANIES = [
    ("SWIGGY", "Swiggy", "no promoter, food delivery"),
    ("ETERNAL", "Zomato / Eternal", "no promoter"),
    ("PAYTM", "Paytm (One 97)", "no promoter, fintech"),
    ("NYKAA", "Nykaa (FSN E-Commerce)", "founder-promoter, e-commerce"),
    ("LICI", "LIC", "PSU insurer"),
    ("HYUNDAI", "Hyundai Motor India", "MNC parent, 100% OFS"),
    ("BAJAJHFL", "Bajaj Housing Finance", "lender"),
    ("TATATECH", "Tata Technologies", "group company"),
    ("HONASA", "Honasa Consumer (Mamaearth)", "founder-led D2C"),
    ("IREDA", "IREDA", "PSU lender"),
    ("WAAREEENER", "Waaree Energies", "manufacturing"),
    ("BHARTIHEXA", "Bharti Hexacom", "telecom, 100% OFS"),
]
OUT = Path(__file__).resolve().parents[1] / "data" / "coverage" / "results.json"


def run(symbol: str) -> dict:
    row: dict = {"symbol": symbol, "errors": [], "timings": {}}
    cache = Cache()

    def timed(name, fn):  # noqa: ANN001, ANN202
        t = time.perf_counter()
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - record and keep going
            row["errors"].append(f"{name}: {type(e).__name__}: {e}")
            row["errors"].append(traceback.format_exc(limit=3)[-600:])
            return None
        finally:
            row["timings"][name] = round(time.perf_counter() - t, 1)

    found = timed("find_company", lambda: lookup.find_company(symbol, cache=cache))
    if not found or not found.company:
        row["errors"].append("company not found")
        return row
    row["company"] = found.company.name
    scan = timed("scan_prospectus", lambda: prospectus.scan_prospectus(symbol, cache=cache))
    docs, _ = exchange.list_exchange_documents(found.company, cache)
    row["documents"] = dict(Counter(f"{d.source or '?'}: {d.doc_type.value}" for d in docs))
    row["website"] = exchange.website_domain(found.company, cache)
    promises = timed("check_promises", lambda: concalls.check_promises(symbol, cache=cache))
    tone = timed("tone_drift", lambda: concalls.tone_drift(symbol, cache=cache))
    svd = timed("say_vs_do", lambda: concalls.say_vs_do(symbol, cache=cache))
    money = timed("trace_ipo_money", lambda: ipo_money.trace_ipo_money(symbol, cache=cache))
    card = timed("report_card", lambda: company_report_card(symbol, cache=cache))
    if scan:
        row["prospectus"] = scan.document.title if scan.document else None
        row["flags"] = [f"{f.severity.value}: {f.title}" for f in scan.flags]
        row["checks_skipped"] = list(scan.checks_skipped)
    if promises:
        row["promises"] = {k.value: v for k, v in promises.counts.items() if v}
    if tone:
        row["tone_quarters"] = len(tone.quarters)
    if svd:
        row["say_vs_do"] = [f"{c.severity.value}: {c.label}" for c in svd.contradictions]
        row["no_promoter"] = svd.no_promoter
    if money:
        row["money_as_of"] = str(money.as_of) if money.as_of else None
        row["money_status"] = money.status.value
    if card:
        row["card_status"] = card.status.value
        row["verdicts"] = [f"{v.area}: {v.label}" for v in getattr(card, "verdicts", [])]
    return row


def main() -> None:
    wanted = sys.argv[1:] or [c[0] for c in COMPANIES]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    results = json.loads(OUT.read_text()) if OUT.exists() else {}
    for sym in wanted:
        t = time.perf_counter()
        row = run(sym)
        row["total_s"] = round(time.perf_counter() - t, 1)
        results[sym] = row
        OUT.write_text(json.dumps(results, indent=2))
        print(f"{sym}: {row['total_s']}s errors={len(row['errors'])} docs={row.get('documents')}",
              flush=True)  # fmt: skip


if __name__ == "__main__":
    main()
