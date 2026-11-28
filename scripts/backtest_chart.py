"""Draw the README backtest chart from data/backtest/results.csv.

One series, so no legend box: the title names it. Recessive axes, a zero line, and direct
labels only on the few most extreme points.

Run: uv run python scripts/backtest_chart.py
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "backtest"

SURFACE, TEXT, MUTED, GRID, SERIES = "#ffffff", "#191919", "#666666", "#e6e6e6", "#257de0"


def main() -> None:
    rows = [r for r in csv.DictReader((DATA / "results.csv").open())
            if not r["excluded"] and r["excess_return_pct"]]  # fmt: skip
    summary = json.loads((DATA / "summary.json").read_text())
    xs = [float(r["risk_score"]) for r in rows]
    ys = [float(r["excess_return_pct"]) for r in rows]

    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=160)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    ax.axhline(0, color=MUTED, linewidth=1, zorder=1)
    ax.scatter(xs, ys, s=46, color=SERIES, edgecolor=SURFACE, linewidth=2, zorder=3)

    # Direct-label only the extremes so the plot stays readable.
    ranked = sorted(range(len(rows)), key=lambda i: abs(ys[i]), reverse=True)[:4]
    for i in ranked:
        ax.annotate(rows[i]["symbol"], (xs[i], ys[i]), xytext=(6, 4), textcoords="offset points",
                    fontsize=8, color=MUTED)  # fmt: skip

    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ax.set_xlabel("Prospectus risk score (0 = no flags, 100 = many serious flags)", color=MUTED,
                  fontsize=9)  # fmt: skip
    ax.set_ylabel("Return since IPO minus Nifty 50 (percentage points)", color=MUTED, fontsize=9)
    rho = summary["spearman_risk_vs_excess_return"]
    ax.set_title(
        f"Risk score vs. return since IPO, {summary['used']} NSE IPOs listed "
        f"Jul 2023–Dec 2024 (Spearman ρ = {rho})",
        color=TEXT,
        fontsize=10,
        loc="left",
    )
    ax.set_xlim(-5, 105)
    fig.text(0.01, 0.01, f"Prices as of {summary['price_date']}. Not investment advice.",
             color=MUTED, fontsize=7)  # fmt: skip
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    out = ROOT / "docs" / "backtest.png"
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print(out)


if __name__ == "__main__":
    main()
