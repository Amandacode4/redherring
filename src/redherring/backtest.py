"""Backtest: does the prospectus risk score say anything about post-IPO returns?

Sample: NSE mainboard (EQ series) listings between START and END, sorted by listing date,
every k-th one (systematic, no hand-picking) up to N candidates. Listings without a SEBI
offer document (demergers, relistings) are dropped and reported.

Return = latest close / final offer price - 1. Benchmark = Nifty 50 over the same dates.
Stocks with a split or bonus since listing are excluded (prices here are unadjusted).

Run:  uv run python -m redherring.backtest [N]
Output: data/backtest/results.csv and data/backtest/summary.json
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import re
import sys
import zipfile

from redherring import lookup
from redherring.analysis.red_flags import run_checks
from redherring.analysis.scoring import prospectus_risk_score
from redherring.prospectus import load_prospectus
from redherring.sources import exchange
from redherring.sources.cache import DATA_DIR, Cache
from redherring.sources.http import SourceUnavailable, new_client, request

START, END = dt.date(2023, 7, 1), dt.date(2024, 12, 31)
OUT = DATA_DIR / "backtest"
BHAV = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{:%Y%m%d}_F_0000.csv.zip"
INDEX = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{:%d%m%Y}.csv"


def _fetch(cache: Cache, kind: str, name: str, url: str) -> bytes:
    return cache.fetch("_nse", kind, name, lambda: _get(url), url=url).path.read_bytes()


def _get(url: str) -> bytes:
    with new_client() as c:
        return request(c, "GET", url).content


def latest_bhavcopy(cache: Cache, today: dt.date) -> tuple[dt.date, dict[str, float]]:
    for back in range(0, 10):
        d = today - dt.timedelta(days=back)
        try:
            raw = _fetch(cache, "bhavcopy", f"{d:%Y%m%d}.zip", BHAV.format(d))
        except SourceUnavailable:
            continue
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            text = z.read(z.namelist()[0]).decode()
        prices = {}
        for row in csv.DictReader(io.StringIO(text)):
            if row["SctySrs"] in ("EQ", "BE", "BZ"):
                prices[row["TckrSymb"]] = float(row["ClsPric"])
        return d, prices
    raise SourceUnavailable("No bhavcopy found in the last 10 days")


def nifty_close(cache: Cache, d: dt.date) -> float | None:
    """Nifty 50 close on `d`, or the next trading day within a week."""
    for fwd in range(0, 7):
        day = d + dt.timedelta(days=fwd)
        try:
            text = _fetch(cache, "indices", f"{day:%d%m%Y}.csv", INDEX.format(day)).decode()
        except SourceUnavailable:
            continue
        for line in text.splitlines():
            if line.startswith("Nifty 50,"):
                return float(line.split(",")[5])
    return None


def _corporate_action(symbol: str, cache: Cache) -> str | None:
    for d in exchange.raw_announcements(symbol, cache):
        if re.search(r"(?i)\bbonus\b|sub-?division|stock split|split of", d.title):
            return d.title[:120]
    return None


def spearman(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 5:
        return None

    def ranks(v: list[float]) -> list[float]:
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return r

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    vx = sum((a - mx) ** 2 for a in rx) ** 0.5
    vy = sum((b - my) ** 2 for b in ry) ** 0.5
    return round(cov / (vx * vy), 3) if vx and vy else None


def _median(v: list[float]) -> float | None:
    if not v:
        return None
    s = sorted(v)
    m = len(s) // 2
    return round(s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2, 1)


def sample(n: int, cache: Cache) -> list:
    companies, _ = exchange.load_equity_list(cache)
    pool = sorted(
        (c for c in companies if c.listing_date and START <= c.listing_date <= END),
        key=lambda c: (c.listing_date, c.nse_symbol),
    )
    step = max(1, len(pool) // n)
    return pool[::step][:n]


def run(n: int = 30, today: dt.date | None = None) -> dict:
    cache = Cache()
    today = today or dt.date.today()
    price_date, prices = latest_bhavcopy(cache, today)
    nifty_now = nifty_close(cache, price_date)
    rows = []
    for c in sample(n, cache):
        row = {"symbol": c.nse_symbol, "name": c.name, "listing_date": c.listing_date.isoformat()}
        try:
            found = lookup.find_company(c.nse_symbol, cache=cache)
            data, doc, _ = load_prospectus(found.company or c, found.documents, None, cache)
        except Exception as e:  # noqa: BLE001 - record and move on
            row["excluded"] = f"error: {type(e).__name__}: {e}"[:200]
            rows.append(row)
            print(row["symbol"], row["excluded"], flush=True)
            continue
        if data is None:
            row["excluded"] = "no SEBI offer document (not an IPO, or not found)"
        elif data.offer_price is None:
            row["excluded"] = (
                f"final offer price not in {doc.title if doc else 'document'} "
                "(SEBI has no final prospectus posted; the RHP shows a price band only)"
                if data.doc_type != "prospectus"
                else "final offer price not found in document"
            )
        elif c.nse_symbol not in prices:
            row["excluded"] = "no current price (suspended or delisted?)"
        elif ca := _corporate_action(c.nse_symbol, cache):
            row["excluded"] = f"split/bonus since listing ({ca})"
        if data is not None:
            results = run_checks(data)
            flags = [r.flag for r in results if r.flag]
            row |= {
                "document": doc.title if doc else "",
                "risk_score": prospectus_risk_score(flags),
                "high_flags": sum(f.severity == "high" for f in flags),
                "flags": ";".join(f.id for f in flags),
                "checks_skipped": len([r for r in results if r.skipped]),
            }
        if "excluded" not in row:
            issue, last = data.offer_price, prices[c.nse_symbol]
            ret = 100 * (last / issue - 1)
            nifty_then = nifty_close(cache, c.listing_date)
            bench = 100 * (nifty_now / nifty_then - 1) if nifty_now and nifty_then else None
            row |= {
                "offer_price": issue,
                "latest_close": last,
                "return_pct": round(ret, 1),
                "nifty_return_pct": round(bench, 1) if bench is not None else None,
                "excess_return_pct": round(ret - bench, 1) if bench is not None else None,
            }
        rows.append(row)
        print(
            row["symbol"],
            row.get("risk_score"),
            row.get("excess_return_pct"),
            row.get("excluded", ""),
            flush=True,
        )

    used = [r for r in rows if "excluded" not in r and r.get("excess_return_pct") is not None]
    xs = [r["risk_score"] for r in used]
    ys = [r["excess_return_pct"] for r in used]
    buckets = {
        "low (<25)": [r for r in used if r["risk_score"] < 25],
        "mid (25-49)": [r for r in used if 25 <= r["risk_score"] < 50],
        "high (>=50)": [r for r in used if r["risk_score"] >= 50],
    }
    summary = {
        "run_date": today.isoformat(),
        "price_date": price_date.isoformat(),
        "window": [START.isoformat(), END.isoformat()],
        "candidates": len(rows),
        "used": len(used),
        "excluded": len(rows) - len(used),
        "spearman_risk_vs_excess_return": spearman(xs, ys),
        "median_excess_return_by_bucket": {
            k: {
                "n": len(v),
                "median_excess_return_pct": _median([r["excess_return_pct"] for r in v]),
            }
            for k, v in buckets.items()
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    cols = [
        "symbol",
        "name",
        "listing_date",
        "document",
        "risk_score",
        "high_flags",
        "flags",
        "checks_skipped",
        "offer_price",
        "latest_close",
        "return_pct",
        "nifty_return_pct",
        "excess_return_pct",
        "excluded",
    ]
    with (OUT / "results.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    print(json.dumps(run(int(sys.argv[1]) if len(sys.argv) > 1 else 30), indent=2))
