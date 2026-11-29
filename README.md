# RedHerring

[![tests](https://github.com/Amandacode4/redherring/actions/workflows/tests.yml/badge.svg)](https://github.com/Amandacode4/redherring/actions/workflows/tests.yml)

**RedHerring reads an Indian company's IPO prospectus and every earnings call since, then tells you in plain English what the prospectus hid, whether management's forecasts can be trusted, where the IPO money went, and whether insiders' actions match their words, with a source for every claim.** It works for any NSE- or BSE-listed company that filed its offer document with SEBI.

It's an [MCP](https://modelcontextprotocol.io) server for Claude. Ask *"Give me a report card on Swiggy"* or *"Did Ola Electric's management keep its promises?"*. It answers from the filings themselves: SEBI offer documents, and the earnings-call transcripts, results, investor presentations and fund-utilisation reports the company publishes. It quotes the page or call each claim comes from.

It is an **accountability tool, not a stock-picking tool.** It says what the filings show and how much weight to give management's word. It never says buy, sell or hold. Its risk score does not predict returns, and the [backtest](#backtest) below shows it.

![Report card: four plain-language verdicts, what this means, what to check next](docs/report-card.png)

## The four verdicts

Every report card opens with four answers on fixed scales, each with a one-line reason. The rules are in [docs/methodology.md](docs/methodology.md), in code and in tests:

| Question | Scale | Based on |
|---|---|---|
| Can you trust management's guidance? | Reliable · Mixed · Unreliable · Not enough history | Targets met vs missed on later results, **and how far the misses fell short** (the "guidance gap", e.g. "their volume targets came in ~47% below what they said") |
| Did the IPO money go where they said? | As promised · Partly changed · Mostly changed · Not applicable | Share of the IPO money moved away from the prospectus's stated uses, per the latest monitoring agency report |
| Are insiders' actions consistent with their words? | Consistent · Some concerns · Major concerns · Not applicable | Promoter selling or pledging near confident earnings-call statements, with the company's stated reason quoted |
| How risky did the IPO prospectus look? | Low · Moderate · High | Eight checks on the offer document, top two reasons in plain words |

Then: **What this means** (3–5 plain bullets) and **What to check next** (e.g. "Ask: why was the battery cell plant money moved?", "Check the next monitoring agency report, due around Feb 2027"). The scores, findings, timelines and citations are one click below.

## What it does

| Tool | Ask it | You get |
|---|---|---|
| `find_company` | "Find ideaForge" | Company record (NSE symbol, ISIN, listing date) and every document RedHerring can read: DRHP/RHP/prospectus from SEBI, concall transcripts, results, pledge, insider and IPO-utilisation filings from NSE |
| `scan_prospectus` | "What did Hyundai's prospectus hide?" | Red flags with severity, the numbers behind each (computed in code) and page citations (PDF page + printed page) |
| `extract_promises` | "What has Ola's management promised?" | A promise ledger: quote, metric, target, deadline, speaker, quarter, citation |
| `check_promises` | "Did DOMS keep its guidance?" | Each promise marked kept / missed / dropped / pending / unverified. Evidence, in order: official quarterly results (revenue), the key-metrics tables in the company's investor presentations (deliveries, orders, gross / EBITDA / PAT margin), then what management reported on later calls. Every `unverified` promise lists the sources checked and why none settled it |
| `tone_drift` | "Is management getting more cautious?" | A cautious-language index per quarter (weighted hedges per 1,000 words of management speech) with the strongest example sentences |
| `say_vs_do` | "Did insiders act on what they said?" | Confident concall statements made within 90 days of a promoter stake fall, pledge or sale. Stake falls are split into shares sold vs dilution (from share counts); sales list the NSE bulk deals and quote the stated reason; pledges quote the filing's stated purpose. Each gets a severity from fixed rules: "shares sold", "dilution, not selling", "explained by filing" … |
| `trace_ipo_money` | "Where did the IPO money go?" | Each stated object of the issue vs the latest utilisation disclosure (monitoring agency report or Reg 32 statement), an "as of" date, use over time, and any change after listing: which object lost money, which gained it, and the approval the report cites |
| `company_report_card` | "Give me the full picture" | Prospectus risk score, management credibility score, top cited findings and a "data as of" line (newest filing used per source), as an interactive card (MCP App) |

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

## Example: Ola Electric (top of the report card)

> **Can you trust management's guidance? — Unreliable.** Met 7 of 11 targets they set; the 4 misses fell short by 28% on average. Treat their forecasts as optimistic.
>
> **Did the IPO money go where they said? — Mostly changed.** ₹1,898 cr (36% of the IPO money) was moved to different uses, including the entire ₹1,228 cr battery cell plant (OCT) budget. Shareholders approved the change.
>
> **Are insiders' actions consistent with their words? — Some concerns.** Promoter Bhavish Aggarwal sold about 2.2% of the company in the quarter to Dec 2025, saying it was "to fully repay a promoter level loan amounting to INR 260 crore". Management sounded confident on an earnings call 44 days after that quarter ended.
>
> **How risky did the IPO prospectus look? — Moderate.** The promoter's stake fell from 45.1% to 36.8% through the IPO; its top 10 suppliers account for 60% of the business.

Where the cell-plant money went, from the monitoring agency report (quarter ended Sep 30, 2026, pp. 5–6): ₹850.6 cr to "organic growth initiatives", ₹300 cr to a debt-repayment object added after the IPO, ₹77 cr to general corporate purposes. The report cites the approval: *"As per the AGM notice held on 22nd August 2025 and postal ballot (remote e-voting) on April 22, 2026"*.

## Example: what it finds on the demo companies

Four companies with different backgrounds were chosen before looking at results. Every figure below is checked against the filing, with page numbers, in [docs/fact-check.md](docs/fact-check.md).

| | Risk score | Credibility | Notable findings |
|---|---|---|---|
| **Ola Electric** (EV, IPO Aug 2024) | 36 | 64 (7 of 11 promises kept) | IPO money moved out of the cell plant after listing (above); 97% of net proceeds used as of Sep 30, 2026. Missed: FY26 target of 3.25–3.75 lakh vehicles (delivered 173,794), second-half FY26 target of 100,000 units (52,936), Q1 FY27 revenue ₹500–550 cr (₹455 cr). Kept: Q1 FY26 revenue and deliveries, Q4 FY26 gross margin, 6 GWh cell capacity. Promoter shares sold in the Dec 2025 quarter (2.19 pp, matching three NSE bulk deals); the company's stated reason, quoted: to "fully repay a promoter level loan amounting to INR 260 crore". Later stake falls were dilution. A promoter pledge disclosed 39 days before a "very optimistic" call; the filing says it was "solely to fund his subscription to the [rights] issue". |
| **Hyundai Motor India** (Oct 2024) | 75 | not scored | 100% offer for sale (the company got no new money); promoter 100% → 82.5%; outstanding litigation of ₹6,243 cr across 1,199 cases ≈ 51% of net worth. |
| **ideaForge** (drones, Jul 2023) | 49 | not scored | FY23: ₹32 cr profit but −₹53 cr operating cash flow; 58% of the issue was offer for sale; IPO proceeds fully used by Jun 2025. |
| **DOMS Industries** (stationery, Dec 2023) | 61 | 100 (6 of 6 promises kept) | Promoter 100% → 74.96% at the IPO, then the foreign promoter FILA sold in two later quarters (4.57 pp, stated aim "increasing the Company's free float"; 7.00 pp, "deleverage"); profit up 6x in the pre-IPO year; revenue-growth, EBITDA- and PAT-margin guidance met (official results and investor presentations); cautious language rose from 0.04 to 1.90 per 1,000 words (first vs last two-quarter averages). |

These are things *worth checking*, not verdicts. DOMS was picked as a likely "clean" control. It still trips several prospectus checks and also kept its guidance, which says as much about the checks as about DOMS. "Not scored" is deliberate: RedHerring won't publish a credibility score from fewer than five resolved promises.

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
3. Restart Claude Desktop. The 8 RedHerring tools appear in the tools menu. Step-by-step checks, including the visual card: [docs/testing-in-claude.md](docs/testing-in-claude.md).

### Remote (custom connector by URL)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/Amandacode4/redherring)

1. Click the button (it reads `render.yaml`), and when asked for `REDHERRING_ALLOWED_HOSTS` enter the service hostname, e.g. `redherring.onrender.com`.
2. Wait for the deploy, then open `https://<host>/health`; it should return `{"status": "ok"}`.
3. In Claude: Settings → Connectors → Add custom connector → `https://<host>/mcp`.

A public instance runs at **`https://redherring.onrender.com/mcp`** (Render free plan).

Notes on hosting:
- Free instances sleep when idle, so the first call after a while takes ~30–60 s to wake.
- **Any company, from the cloud.** RedHerring identifies itself honestly and never gets around bot protection. From the cloud, two sources answer: SEBI, for offer documents, and the **company's own website**, for transcripts, results, investor presentations and monitoring agency reports. Listed companies must publish these under SEBI's LODR rules. NSE and BSE's APIs don't answer an honest client, from the cloud or from home (see [docs/sources.md](docs/sources.md)). Their past data for the four demo companies is in a bundled snapshot, and responses that use it say so with its date.
- **First-time analysis of a new company is slow**: about 3 minutes on a laptop, and around 10 minutes on Render's free plan, whose CPU is roughly a tenth of a laptop's (Swiggy's 541-page prospectus took 4 minutes there). That covers downloading and reading the prospectus, crawling the company's investor pages, and reading its filings. If it isn't done within ~40 s, the tool replies "processing", with what's finished so far; ask again for the result. Later calls are fast. Parsed results survive restarts only if a persistent store is configured (`REDHERRING_STORE_URL` / `REDHERRING_STORE_KEY`, Supabase Storage).
- **Coverage**: results on 12 well-known companies outside the demo set are in [docs/coverage.md](docs/coverage.md).

To run the HTTP server yourself:
```bash
uv run redherring --transport http --host 0.0.0.0 --port 8000   # serves /mcp and /health
```
The `Dockerfile` (Python 3.12, uv, Tesseract for scanned filings) was built and tested locally with Colima: the container passes `/health`, lists the 8 tools over streamable HTTP, and ran `find_company` + `scan_prospectus` for DOMS from an empty cache (live SEBI/NSE fetches) with the same result as a local run.

## How it works

```
SEBI public-issue search ─────► DRHP / RHP / prospectus PDF ──► sections ──► tables ──► 8 checks
Company website (IR pages) ──┐
NSE (cache/snapshot) ────────┴► transcripts, results, presentations ──► promises, tone
                                monitoring agency / Reg 32 reports ──► money trail
NSE shareholding / deals (cache/snapshot) + company statements ──────► say vs do
All of it ──► four verdicts (published rules) ──► what this means · what to check next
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

**Takeaway.** The checks are useful for what they're built for: pointing a reader at specific pages worth questioning. **The score does not predict returns, and RedHerring shouldn't be used as if it did.** Most of these IPOs trailed the index whatever their score, which is a known pattern in Indian IPOs and says nothing about the checks.

## Known limitations

- **Sources.** NSE and BSE's APIs don't answer an honestly identified client. RedHerring won't disguise itself, so promoter shareholding history, pledges and bulk deals are only available for the four demo companies (bundled snapshot). For other companies the insider verdict usually says "Not enough data". Some company websites block automated readers (e.g. nykaa.com returns 403) or build their investor pages with JavaScript; then no transcripts are found, and the response says so.
- **Data freshness.** Filings are cached (announcements and shareholding for a day, offer documents permanently). Utilisation is only as recent as the latest monitoring agency report or Reg 32 statement, which are filed about 45 days after each quarter, and every money-trail answer shows its "as of" date.
- **Tone is keyword-based.** The cautious-language index weights explicit hedges ("difficult to predict", "visibility is limited", "subject to") over problem words, and ignores problems described as resolved ("challenges are now behind us"). It can still misread context, so read the example sentences before drawing conclusions.
- **Promise deadlines are sometimes inferred.** When management gives no time frame, RedHerring assumes about four quarters and marks the promise `deadline_inferred`. Promise extraction is pattern-based: it catches quantified guidance and misses vague promises.
- **Kept/missed: what settles a promise.** Company-level revenue and revenue growth: official consolidated results (growth computed in code; each figure cross-checked across filings). Deliveries, orders and gross / EBITDA / PAT margin: the key-metrics tables in the company's investor presentations, read by column position and cross-checked across every presentation that repeats them. Everything else: numbers management stated on later calls, matched by unit, kind, scope, period and size. A full-year target needs a full-year number. Capex, plant capacity and market share are rarely in tables, so those promises often stay `unverified`; each says which sources were checked. Scanned filings are read with OCR (Tesseract); a page OCR can't read is skipped, never guessed.
- **A promoter stake fall can be dilution, not selling.** say_vs_do says so whenever a share allotment happened in the same quarter. A pledge is borrowing against shares, not a sale, and the filing's stated purpose is quoted.
- **Parsing is heuristic.** Offer documents follow SEBI's ICDR layout, but tables vary. When a value can't be read reliably, the check is skipped with a reason, never guessed. Regression tests pin values hand-checked on the demo filings.
- **Related parties.** RedHerring uses the summary table's own "total related party transactions" when the table states one. Otherwise it adds up the transaction rows, which is an estimate and is never rated high severity. Period-end balances are kept separate and never count toward severity.
- **Companies without a promoter** (Swiggy, Zomato/Eternal, Paytm…): promoter checks are marked "Not applicable" with the reason. Investors selling in the IPO are reported under the offer for sale.

## Development

```bash
uv sync
uv run pytest            # real-filing regression tests skip if the PDFs aren't cached
uv run ruff check . && uv run ruff format .
uv run python -m redherring.backtest 45
uv run python scripts/backtest_chart.py
```

Layout: `sources/` (SEBI, NSE, company websites, cache, transcripts), `parsing/` (PDF, sections, tables, financials, offer, transcripts, deviation statements, monitoring agency reports), `analysis/` (red flags, promises, tone, say-vs-do, scoring), `ui/` (MCP App card), `server.py` (tools).

More: [methodology](docs/methodology.md) · [sources](docs/sources.md) · [coverage](docs/coverage.md) · [fact-check of every headline claim](docs/fact-check.md) · [testing in Claude Desktop](docs/testing-in-claude.md) · [demo script](docs/demo-script.md) · [build plan](PLAN.md).

---

*RedHerring flags items worth checking; it is not investment advice. Verify against the original filings before making any decision.*
