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
- [x] Deployed to Render (Nov 29): https://redherring.onrender.com/mcp. Verified health, tool list and report cards; NSE blocks cloud IPs, so the demo set is served from a bundled snapshot (`data/seed/`)
- [ ] Add it in Claude as a custom connector and retest (Aman; docs/testing-in-claude.md §7)

## Phase 9 — Ship (Dec 10–11)
- [x] README: pitch, tools table, connect steps, backtest chart, limitations, not-investment-advice note
- [ ] 30-second GIF for the README (Aman: record from Claude Desktop; see docs/demo-script.md)
- [ ] 1–2 minute demo video (Aman: script in docs/demo-script.md, numbers verified in docs/fact-check.md)
- [ ] Submit the form early on **Dec 11** (repo public, video + screenshots linked)

## Quality pass (Nov 28) ✅
An independent review of `company_report_card("Ola Electric")` found the problems below. Each was fixed, checked on all 4 demo companies, and committed separately.
- [x] **Fix 1, stale money trail.** It used a Dec 2024 deviation statement although monitoring agency reports existed to Sep 2026. Added a monitoring-report parser (IPO and QIP sections split; ₹ crore vs ₹ million calibrated against the prospectus). The trail now uses the newest source and shows `as_of`, per-quarter history and objects changed after listing (Ola: cell capex ₹1,227.6 cr → nil; new ₹870 cr object). Shown on the card.
- [x] **Fix 2, promises stuck on pending.** Promises now resolve once a call covers the deadline; missing deadlines are inferred (4 quarters) and flagged; ambiguous % targets and non-commitments are rejected; actuals must match kind, scope, period and size. Precision over volume: Ola has 1 resolved promise, honestly not enough to score.
- [x] **Fix 3, missing quarters.** Speaker labels repeated on every page were stripped as headers, and bulleted 2025 layouts weren't parsed. Ola 6 → 10 of 10 quarters. Every listed transcript gets a coverage record; skipped ones are named in notes.
- [x] **Fix 4, tone counted confident lines as hedges.** Weighted cautious-language index (strong hedges vs problem words; resolution phrases cancel; modals need a business subject); renamed and reworded.
- [x] **Fix 5, fact-check.** `docs/fact-check.md`: 23 claims sourced with page numbers. Fixed the Hyundai litigation case count (9 → 1,199), the DOMS promoter total (→ 100.00 → 74.96), stale Ola money and hedging figures, and the pledge wording (now quotes the filing's stated purpose).
- [x] **Fix 6, remaining items.** Docker not available on this machine (image steps verified on Python 3.12 instead); `docs/testing-in-claude.md` written; README covers local and remote connection.
- [x] **Nov 29, no-input follow-ups:** CI on GitHub Actions (badge), repo description/topics, official consolidated revenue from results filings settles revenue promises, OCR for scanned filings (Ola Q2 FY27, Hyundai now read), Docker image built and tested end to end with Colima.
- [x] **Fix 7, docs.** README leads with the accountability pitch and "Known limitations"; demo script uses verified numbers.

## Polish pass (Nov 29) ✅
A second review of the Ola report card. Each fix checked on all 4 demo companies and committed separately.
- [x] **Fix 1, too many unverified promises.** Investor-presentation KPI tables added as evidence (deliveries, orders, gross/EBITDA/PAT margin; cross-checked across filings). Quantity parsing rewritten: units fit metrics, counts in lakh/million become units, product generations/cell formats/duties/thresholds/range upper bounds rejected. Deadline bugs fixed (Q4 skipped by day arithmetic; "next quarter"; month deadlines). Every unverified promise lists the sources checked. Ola: kept 2 / missed 1 / pending 1 / unverified 12 → kept 7 / missed 4 / pending 1 / unverified 6, credibility 63.6.
- [x] **Fix 2, say vs do severities.** Share counts from shareholding XBRL split stake falls into sold vs dilution; stated pledge purposes quoted and graded; rules in `severity_for` with tests.
- [x] **Fix 3, IPO money.** Objects added after the IPO are named from the monitoring report's cost-of-objects table ("unnamed in source" + page if unreadable); the reallocation finding names where money moved and cites the approval.
- [x] **Fix 4, tone.** Every quarter with a score above 0 shows 1–3 example sentences (tested).
- [x] **Fix 5, speed.** Report card in 0.1–0.7 s per demo company on a warm cache/snapshot (target < 30 s).
- [x] **Fix 6, freshness.** `data_as_of` on the report card and visual card: newest call, results period actually read, presentation, shareholding, IPO money report, prospectus. Unreadable newer filings are named (ideaForge Nov 2026 results).
- [x] **Fix 7, docs and deploy.** README leads with the cell-plant reallocation; fact-check rows 24–34 added; demo script rewritten; CLAUDE.md has the promise-settling and severity rules; seed rebuilt.

## Review fixes (Nov 29, second review)
- [x] Promoter sales list NSE bulk/block deals and quote the stated reason (Ola: ₹260 cr loan repayment → MEDIUM).
- [x] Tone headline names the two-quarter averages it compares; scorer weights forward uncertainty over problem words.
- [x] Segment guidance (Ola BESS ₹100 cr / 6–8K units) scoped from the analyst's question.
- [x] Status 'partial' only when output is missing; snapshot use is 'ok' with a dated note on the card.

## v2: any company, readable report (Nov 29)
- [x] Honest User-Agent; `/diagnostics` probes sources from the host; docs/sources.md (SEBI + company websites work from Render; NSE/BSE APIs don't)
- [x] Company websites as a source (IR crawl on the official domain), merged and de-duplicated; source on every citation
- [x] Big prospectuses: Swiggy (541 pages) 93 s → 9 s locally (TOC regex), OCR capped, peak RSS ~240 MB locally
- [x] Background jobs: "processing" + progress for first-time analyses
- [x] Optional persistent store for parsed results (Supabase Storage; needs Aman's project + env vars)
- [x] No-promoter companies; related-party transactions vs balances; lenders skip leverage check; renamed companies; SEBI relative links
- [x] Coverage run on 12 unseen companies (docs/coverage.md)
- [x] Four plain-language verdicts, what this means, what to check next, plain findings, short object names; card redesigned
- [x] docs/methodology.md, README, CLAUDE.md
- [ ] Parse shareholding-pattern PDFs from company websites (insider verdict for non-demo companies)

## After the hackathon
Roadmap, in order:
1. **Quarterly results, beyond revenue.** Done Nov 29 for consolidated revenue, and margins/deliveries/orders via investor-presentation tables. Next: capex from half-yearly cash-flow statements, rotated-page OCR (ideaForge's consolidated statements), and the garbled ideaForge Nov 2026 results.
2. **Company-website transcripts**: per-company fetchers for filers that post only cover letters on NSE (Hyundai).
3. **Watchlist mode**: re-check on each new filing and alert when the money trail changes, a pledge appears or credibility drops (paid tier).
4. **Hosted deployment hardening**: OAuth, rate limits, persistent cache (object storage), a privacy policy and a security review → submit to the Claude Connectors Directory.
5. **Plugin bundle**: MCP server plus a due-diligence Skill that knows how to read the report card and ask follow-up questions.
6. Broader coverage: BSE-only listings, rights issues and QIPs in the money trail, SME IPOs.

## Cut list (if behind schedule, cut in this order)
1. Backtest → shrink to 5–10 IPOs
2. Visual card → text report card only
3. `trace_ipo_money` → show stated objects and reported use side by side, no matching
