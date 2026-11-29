"""Build data/seed/: a committed snapshot of the demo companies' parsed data.

Why: NSE blocks cloud IPs (Render gets HTTP 403), so a hosted server can't fetch
transcripts, shareholding, pledges or utilisation reports. The seed holds what the tools
need for the four demo companies: parsed outputs (JSON), exchange announcement and
shareholding JSON, SEBI search results, and pledge-filing text. No PDFs.

Responses that use it say "bundled snapshot" with its date. Regenerate after any parser
version bump (otherwise the seed's files won't match the new cache keys):

    uv run python scripts/build_seed.py
"""

from __future__ import annotations

import shutil
from pathlib import Path

from redherring import ipo_money, official, presentations, prospectus
from redherring.sources import transcripts
from redherring.sources.cache import CACHE_DIR, SEED_DIR, slugify
from redherring.sources.exchange import find_demo_manifest

DEMO = ["OLAELEC", "HYUNDAI", "IDEAFORGE", "DOMS"]


def _copy(src: Path, dst_root: Path) -> int:
    n = 0
    for f in [src, src.with_name(src.name + ".meta.json")]:
        if f.exists():
            dst = dst_root / f.relative_to(CACHE_DIR)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
            n += f.stat().st_size
    return n


def main() -> None:
    if SEED_DIR.exists():
        shutil.rmtree(SEED_DIR)
    wanted = {
        "parsed": f".v{prospectus.PARSER_VERSION}.json",
        "transcripts_parsed": f".v{transcripts.PARSER_VERSION}.json",
        "transcripts_status": f".v{transcripts.PARSER_VERSION}.json",
        "monitoring_parsed": f".v{ipo_money.PARSER_VERSION}.json",
        "deviation_parsed": f".v{ipo_money.PARSER_VERSION}.json",
        "results_parsed": f".v{official.PARSER_VERSION}.json",
        "presentations_parsed": f".v{presentations.PARSER_VERSION}.json",
        "website": "",  # domain.txt + the crawl's document list (so a fresh server needn't recrawl)
        "insider_texts": ".txt",
        "sebi_search": "filings.v6.json",
    }
    total = 0
    for sym in DEMO:
        company = find_demo_manifest(sym).company
        by_name = CACHE_DIR / slugify(company.name)
        for kind, suffix in wanted.items():
            for f in sorted((by_name / kind).glob(f"*{suffix}")):
                total += _copy(f, SEED_DIR)
        by_symbol = CACHE_DIR / slugify(sym)
        for rel in ["nse_announcements/announcements.json", "nse_shareholding/shareholding.json"]:
            total += _copy(by_symbol / rel, SEED_DIR)
        for f in sorted(
            [*(by_symbol / "shp_counts").glob("*.json"), *(by_symbol / "nse_deals").glob("*.json")]
        ):
            if not f.name.endswith(".meta.json"):
                total += _copy(f, SEED_DIR)
    total += _copy(CACHE_DIR / slugify("_nse") / "master" / "EQUITY_L.csv", SEED_DIR)
    print(f"seed written to {SEED_DIR} ({total / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
