# RedHerring build plan (Nov 28 → Dec 11, 2026)

Tick items as they're done. Each phase ends with something that works end to end, so there's always a submittable version.

## Phase 1 — Foundations (Nov 28–29)
- [x] `uv` project, `pyproject.toml`, ruff, pytest, `.gitignore` (data/cache)
- [x] FastMCP server with all 8 tools stubbed, returning typed placeholder responses
- [x] Connect the stub server to Claude Desktop and confirm the tools show up (config added Nov 28; confirm in the Desktop UI after restart)
- [x] `parsing/pdf.py`: text extraction with page map + section splitter
- [x] `sources/sebi.py` + `sources/exchange.py` with local-PDF fallback and cache
- [x] Pick **4 demo companies** (mix: 1–2 recent IPOs, 1–2 listed 2–3 years ago with several concalls). Save their docs to `data/demo/`
- **Done when:** `find_company` returns real document lists for the demo set ✅ (Nov 28)
- Notes: demo set = Ola Electric, Hyundai Motor India, ideaForge, DOMS. mcp SDK is v2
  (`MCPServer`, formerly FastMCP). NSE announcements work live; BSE API is blocked (403).
  RHPs are 7–30 MB, so they stay in `data/cache/`, not `data/demo/`.

## Phase 2 — Prospectus scanner (Nov 30–Dec 1)
- [x] `parsing/financials.py`: pull 3-year P&L, cash flow, balance sheet from the DRHP
- [x] Implement the 8 red-flag checks in `analysis/red_flags.py`, each with tests
- [x] `scan_prospectus` returns flags with severity + page citations
- **Done when:** running it in Claude on a demo company gives a cited red-flag list you'd trust

## Phase 3 — Promises + tone (Dec 2–3)
- [x] Transcript fetch + parse for the last 8 quarters
- [x] `extract_promises`: structured promise ledger (metric, target, deadline, quarter, cite)
- [x] `check_promises`: match promises to later results → kept / missed / dropped / pending
- [x] `tone_drift`: hedging-phrase score per quarter + example phrases
- **Done when:** a demo company shows a believable promise timeline

## Phase 4 — Say vs Do (Dec 4)
- [x] Fetch promoter shareholding + pledge disclosures by quarter
- [x] Align with concall dates; flag bullish talk near insider selling/pledging
- **Done when:** at least one demo company shows a real, cited contradiction (or a clean "none found")

## Phase 5 — IPO money trail + report card (Dec 5)
- [x] Parse "Objects of the Issue" from the prospectus
- [x] Parse later utilisation / deviation disclosures
- [x] `trace_ipo_money` + `company_report_card` with both scores
- **Done when:** the report card works for all 4 demo companies

## Phase 6 — Visual report card (Dec 6–7)
- [x] Check the current MCP Apps (interactive UI) spec and Claude support before starting
- [x] Risk gauge, promise timeline (kept/missed/dropped colours), IPO money bar
- **Done when:** the card renders inside Claude for a demo company

## Phase 7 — Backtest (Dec 8)
- [x] Run `scan_prospectus` on 15–30 IPOs from 2–3 years ago
- [x] Compare risk score vs price performance since listing; chart it for the README
- [x] Report honestly, including where it's wrong

## Phase 8 — Hosting (Dec 9)
- [x] Remote HTTP transport + Dockerfile/render.yaml (deploy itself needs Aman's account)
- [ ] Connect to Claude by URL as a custom connector and retest everything

## Phase 9 — Ship (Dec 10–11)
- [x] README: pitch, tools table, connect steps, backtest chart, limitations, not-investment-advice note
- [ ] 30-second GIF for the README (record from Claude Desktop; see docs/demo-script.md)
- [ ] 1–2 minute demo video
- [ ] Submit the form early on **Dec 11** (repo public, video + screenshots linked)

## After the hackathon
- Watchlist mode: re-score on new filings, alert on credibility drops (paid tier)
- Plugin bundle: MCP + a due-diligence Skill
- OAuth, privacy policy, security review → submit to the Claude Connectors Directory

## Cut list (if behind schedule, cut in this order)
1. Backtest → shrink to 5–10 IPOs
2. Visual card → text report card only
3. `trace_ipo_money` → show stated objects and reported use side by side, no matching
