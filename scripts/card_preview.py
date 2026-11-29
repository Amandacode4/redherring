"""Render the visual report card locally (the same HTML Claude shows) and screenshot it.

    uv run python scripts/card_preview.py OLAELEC            # -> docs/report-card.png
    uv run python scripts/card_preview.py SWIGGY out.png

Needs Google Chrome (headless). The HTML file is also kept next to the PNG for a look in
any browser.
"""

from __future__ import annotations

import json
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from redherring.report_card import company_report_card

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def main() -> None:
    sym = sys.argv[1] if len(sys.argv) > 1 else "OLAELEC"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "docs/report-card.png").resolve()
    card = company_report_card(sym).model_dump(mode="json")
    page = files("redherring.ui").joinpath("report_card.html").read_text(encoding="utf-8")
    inject = (
        "<script>document.documentElement.dataset.theme = 'light';"
        "window.addEventListener('load', () => window.__redherringRender("
        + json.dumps(card).replace("</", "<\\/")
        + "));</script>"
    )
    html = out.with_suffix(".html")
    html.write_text(page.replace("</body>", inject + "</body>"), encoding="utf-8")
    subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
         f"--screenshot={out}", "--window-size=900,820", html.as_uri()],
        check=True, capture_output=True, timeout=60,
    )  # fmt: skip
    print(f"wrote {out} and {html}")


if __name__ == "__main__":
    main()
