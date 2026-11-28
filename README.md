# RedHerring

**RedHerring reads an Indian company's IPO prospectus and every earnings call since, then shows you what it hid, what it promised, and whether its words match what insiders are doing.**

It's an [MCP](https://modelcontextprotocol.io) server. Connect it to Claude and ask things like *"Run a report card on Ola Electric"* or *"What did DOMS management promise, and did they deliver?"*

![Report card MCP App (local preview of the same HTML Claude renders)](docs/report-card.png)

## What it does

| Tool | Ask it | You get |
|---|---|---|
| `find_company` | "Find ideaForge" | Company record (NSE symbol, ISIN, listing date) and every document RedHerring can read: DRHP/RHP/prospectus from SEBI, concall transcripts, results, pledge, insider and IPO-utilisation filings from NSE |
| `scan_prospectus` | "What did Hyundai's prospectus hide?" | Red flags with severity, the numbers behind each (computed in code) and page citations (PDF page + printed page) |
| `extract_promises` | "What has Ola's management promised?" | A promise ledger: quote, metric, target, deadline, speaker, quarter, citation |
| `check_promises` | "Did DOMS keep its guidance?" | Each promise marked kept / missed / dropped / pending / unverified, with the later quote that settles it |
| `tone_drift` | "Is management getting more cautious?" | Hedging phrases per 1,000 words of management speech, by quarter, with example sentences |
| `say_vs_do` | "Did insiders act on what they said?" | Confident concall statements made within 90 days of a promoter stake fall, pledge or sale |
| `trace_ipo_money` | "Where did the IPO money go?" | Each stated object of the issue vs reported utilisation from the quarterly Reg 32 statements |
| `company_report_card` | "Give me the full picture" | Prospectus risk score, management credibility score and top cited findings, as an interactive card (MCP App) |

### The 8 prospectus checks

1. **Profit without cash**: profitable but negative operating cash flow in any of the last 3 years
2. **Pre-IPO jump**: a sharp profit or revenue spike in the year right before listing
3. **Offer for sale share**: how much of the issue is existing shareholders cashing out
4. **Promoter stake drop**: promoter holding before vs after the offer
5. **Debt vs proceeds**: leverage, and how much of the fresh money repays loans
6. **Concentration**: dependence on the top few customers or suppliers
7. **Related party transactions**: size relative to revenue
8. **Contingent liabilities and litigation**: relative to net worth

Thresholds are in [`analysis/red_flags.py`](src/redherring/analysis/red_flags.py), written down so you can argue with them.

## Example: what it finds on the demo companies

Four companies with different backgrounds were chosen before looking at results:

| | Prospectus risk | Notable findings |
|---|---|---|
| **Ola Electric** (EV, IPO Aug 2024) | 36 | Promoter holding 45.1% → 36.8% through the IPO; a promoter pledge disclosed 39 days before a "very optimistic" call; 46% of general-corporate-purposes money used vs 7% of money earmarked for the stated objects; hedging language up 2.3x since listing |
| **Hyundai Motor India** (Oct 2024) | 75 | 100% offer for sale (company got no new money); promoter 100% → 82.5%; contingent liabilities + litigation exposure ≈ 51% of net worth |
| **ideaForge** (drones, Jul 2023) | 49 | FY23: ₹32 cr profit but −₹53 cr operating cash flow; 58% of the issue was OFS |
| **DOMS Industries** (stationery, Dec 2023) | 61 | Promoter 99.99% → 74.98%; profit up 6x in the pre-IPO year; revenue-growth and EBITDA-margin guidance mostly met on later calls |

These are things *worth checking*, not verdicts. DOMS was picked as a likely "clean" control; it still trips several checks, which says as much about the checks as about DOMS.

## Connect to Claude

### Claude Desktop (local)
1. Install [uv](https://docs.astral.sh/uv/), clone this repo, run `uv sync`.
2. Claude Desktop → Settings → Developer → Edit Config, and add under `"mcpServers"`:
   ```json
   "redherring": {
     "command": "/Users/<you>/.local/bin/uv",
     "args": ["--directory", "/absolute/path/to/redherring", "run", "redherring"]
   }
   ```
   Use the absolute path to `uv` (`which uv`); Claude Desktop doesn't load your shell PATH.
3. Restart Claude Desktop. The 8 RedHerring tools appear in the tools menu.

### Remote (custom connector by URL)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Amandacode4/redherring)

1. Click the button (it reads `render.yaml`), and when asked for `REDHERRING_ALLOWED_HOSTS` enter the service hostname, e.g. `redherring.onrender.com`.
2. Wait for the deploy, then open `https://<host>/health`; it should return `{"status": "ok"}`.
3. In Claude: Settings → Connectors → Add custom connector → `https://<host>/mcp`.

Note: free instances sleep when idle (first call takes ~30 s), the cache is wiped on restart, and exchange sites may treat cloud IPs more strictly than home connections. Responses say so when a source is unavailable.

To run the HTTP server yourself:
```bash
uv run redherring --transport http --host 0.0.0.0 --port 8000   # serves /mcp and /health
```
Deploy with the included `Dockerfile` / `render.yaml`, set `REDHERRING_ALLOWED_HOSTS` to your public hostname, then in Claude add a custom connector pointing at `https://<host>/mcp`.

## How it works

```
SEBI public-issue search ──► DRHP / RHP / prospectus PDF ──► sections ──► tables ──► 8 checks
NSE announcements ─────────► concall transcripts ──────────► speaker turns ──► promises, tone
NSE shareholding + filings ► promoter stake, pledges ──────────────────────────► say vs do
NSE Reg 32 statements ─────► object-wise utilisation ──────────────────────────► money trail
```

Design rules (from [CLAUDE.md](CLAUDE.md)):
- **Numbers are computed in code, never by the model.** Financial tables are rebuilt from PDF word coordinates and each column is mapped to its period; units are normalised to ₹ crore. Promise extraction and checking are also pattern-based and deterministic. Claude reads the output and explains it.
- **Every claim carries a citation**: document, PDF page and printed page, or quarter + transcript, with a URL.
- **Read-only, no advice.** Outputs say "worth checking", and every response carries a not-investment-advice line.
- **Degrade gracefully.** Every source sits behind `sources/` with an on-disk cache and an offline fallback. When something fails, the response says what was used instead; it never fills a gap with a guess. You can always pass a local PDF to `scan_prospectus`.

## Backtest

Does the prospectus risk score say anything about how an IPO did afterwards? Short answer: **a little, in the expected direction, and not reliably.** Reproduce with `uv run python -m redherring.backtest 45`; raw results are in [`data/backtest/results.csv`](data/backtest/results.csv).

![Risk score vs return since IPO](docs/backtest.png)

**Setup.** NSE mainboard listings from Jul 2023 to Dec 2024, sorted by listing date, taking every k-th one to get 45 candidates (systematic, not hand-picked). Return = close on 27 Nov 2026 ÷ final offer price − 1, minus the Nifty 50's return over the same period. No dividends, no adjustment for anything else.

**Who dropped out (23 of 45), and why:** 19 had no SEBI offer document because they weren't IPOs (demergers, SME migrations, moves from BSE). 3 had no final prospectus posted on SEBI, only an RHP with a price band. 1 had a stock split, so its unadjusted prices would mislead. **22 IPOs were used.**

| Risk score bucket | IPOs | Median return vs Nifty |
|---|---|---|
| Low (< 25) | 6 | −32 pp |
| Mid (25–49) | 12 | −14 pp |
| High (≥ 50) | 4 | −67 pp |

Spearman rank correlation between risk score and excess return: **ρ = −0.17**. That's in the expected direction, but with 22 IPOs anything below about |0.42| is indistinguishable from noise, and the buckets aren't even monotonic.

**Where it's wrong:**
- **DOMS** (risk 61) beat the Nifty by 168 pp. The flags that fired (heavy OFS, promoter selling down to 75%, a profit jump before the IPO) were real, but the business kept growing. Insiders selling doesn't mean the business is weak.
- **IRM Energy** (risk 0, no flags) trailed the Nifty by 87 pp. A clean prospectus doesn't protect against a valuation or sector de-rating.
- **Lenders were false positives** in the first run: for banks and NBFCs, loans given out count as operating cash outflow, so "profit without cash" fired for Muthoot Microfin, Aadhar Housing Finance and Bajaj Housing Finance. Fixed: the check now detects lenders and skips with a reason.

**Takeaway.** The checks are useful for what they're built for: pointing a reader at specific pages worth questioning. As a stock-picking signal the score is weak. Most of these IPOs trailed the index whatever their score, which is a known pattern in Indian IPOs and says nothing about the checks.

## Limitations (read these)

- **Parsing is heuristic.** Offer documents follow SEBI's ICDR layout, but table formats vary. When a value can't be read reliably, the check is *skipped with a reason*, not guessed. Regression tests pin the values hand-checked on the four demo prospectuses.
- **Promise matching is pattern-based.** It catches quantified guidance ("EBITDA margin of 16–17% for FY26") and misses vague promises. "Kept/missed" compares numbers management later *said on calls*, not audited results. Always read the two quotes.
- **A promoter stake fall can be dilution, not selling.** say_vs_do says so whenever a share allotment happened in the same quarter. A pledge is borrowing, not a sale.
- **Related-party size is an upper bound**: it sums every row of the summary table, including period-end balances.
- **Some data isn't reachable by scripts.** NSE's quote, insider-trading and pledge APIs and BSE's API block or return nothing. Some companies (e.g. Hyundai) file only a cover letter on NSE, with the transcript on their own website, so RedHerring reports the link instead.
- **Small samples.** Credibility needs at least 5 promises with a known outcome before it's scored.

## Development

```bash
uv sync
uv run pytest            # 124 tests; real-prospectus tests skip if PDFs aren't cached
uv run ruff check . && uv run ruff format .
uv run python -m redherring.backtest 45
uv run python scripts/backtest_chart.py
```

Layout: `sources/` (SEBI, NSE, cache), `parsing/` (PDF, sections, tables, financials, offer, transcripts, utilisation), `analysis/` (red flags, promises, tone, say-vs-do, scoring), `ui/` (MCP App card), `server.py` (tools).

---

*RedHerring flags items worth checking; it is not investment advice. Verify against the original filings before making any decision.*
