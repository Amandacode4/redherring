"""Hosted-mode smoke test: report cards for the demo set from the bundled snapshot alone.

Run inside the Docker image with NSE hosts blocked (as on Render, where NSE returns 403):

    docker run --rm --add-host www.nseindia.com:127.0.0.1 \\
        --add-host nsearchives.nseindia.com:127.0.0.1 \\
        --entrypoint "" redherring:ci uv run --no-sync python scripts/hosted_check.py

Fails if a card is missing, comes back without data, or takes 30 s or more.
"""

from __future__ import annotations

import sys
import time

from redherring.report_card import company_report_card

DEMO = ["OLAELEC", "HYUNDAI", "IDEAFORGE", "DOMS"]
LIMIT_S = 30.0


def main() -> int:
    failed = False
    for sym in DEMO:
        t = time.perf_counter()
        card = company_report_card(sym)
        took = time.perf_counter() - t
        ok = (
            card.company is not None
            and card.prospectus_risk_score is not None
            and bool(card.data_as_of)
            and took < LIMIT_S
        )
        failed |= not ok
        counts = {k.value: v for k, v in card.promise_counts.items() if v}
        print(
            f"{'OK ' if ok else 'BAD'} {sym}: {took:.1f}s risk={card.prospectus_risk_score} "
            f"credibility={card.management_credibility_score} promises={counts}"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
