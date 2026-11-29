# Fact-check of headline claims

Every claim used in the README, the demo script or the report card, checked against the source filing. Page numbers are **PDF page (printed page)**. Amounts in filings are ₹ million unless stated; RedHerring converts to ₹ crore (÷10). Checked 2026-11-28 against the cached filings in `data/cache/`; promise, say-vs-do and IPO-money rows re-checked 2026-11-29 after the polish pass.

✅ verified · ⚠️ true but needed context or rewording (fixed) · ❌ wrong (fixed in code/docs)

## Prospectus claims

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 1 | ideaForge reported a profit of ₹32.0 cr in FY23 but operating cash flow of −₹53.2 cr | Prospectus (Jul 2023) p.25 (21): "Profit/(Loss) for the year **319.88** 440.06 (146.26)" for FY23/FY22/FY21, ₹ million. p.70 (66), Restated cash flow, columns 2022-23/2021-22/2020-21: "Net cash generated from/(used in) from Operating Activities **(532.30)** 665.20 (308.13)" | ✅ |
| 2 | ideaForge: 58% of the issue was an offer for sale | p.64 (60): Fresh Issue ₹2,400.00 mn; Offer for Sale ₹3,272.45 mn → 3,272.45 ÷ 5,672.45 = 57.7% | ✅ |
| 3 | Hyundai's IPO was 100% offer for sale; the company got no new money | p.95 (90): "Offer for Sale 142,194,700 Equity Shares … aggregating to ₹ **278,556.83 million**" (no Fresh Issue row). p.22 (17): "Our Company will not receive any proceeds from the Offer." | ✅ |
| 4 | Hyundai promoter holding 100% → 82.5% | p.22 (17): "Hyundai Motor Company 812,541,100 **100.00** 670,346,400 **82.50**" | ✅ |
| 5 | Hyundai: "contingent liabilities + litigation ≈ 51% of net worth" | p.24 (19): contingent liabilities 31,461.02 + 7,083.78 = 38,544.80 mn (₹3,854.5 cr). p.23 (18): litigation amounts 2.50 + 62,418.13 + 10.05 = 62,430.68 mn (₹6,243.1 cr). p.22 (17): Net Worth (Jun 30, 2024) 121,487.10 mn (₹12,148.7 cr). 6,243.1 ÷ 12,148.7 = **51.4%**. The check uses the **larger** of the two (they overlap), not the sum. | ⚠️ README wording fixed to "litigation exposure ≈ 51% of net worth" |
| 6 | Hyundai outstanding litigation: number of cases | p.23 (18): "Against our Company 4 **134@** 2 NA **1,052^** 62,418.13" etc. Total **1,199** cases. RedHerring reported **9** because footnote marks ("@", "^") made it skip those cells. | ❌ fixed (`parsing/offer.py`, regression test added) |
| 7 | Ola promoter + promoter group 45.14% → 36.78% | p.19 (15): Bhavish Aggarwal 36.94 → 30.02; ANI Technologies 4.35 → 3.64; Indus Trust 3.85 → 3.12; Naresh Kumar Aggarwal "Negligible". Sum 45.14 → 36.78. (The table's own Total, 84.35 → 68.57, also includes investor selling shareholders, so it isn't used.) | ✅ |
| 8 | DOMS promoter holding 99.99% → 74.98% | p.26 (22): "Total 56,250,218 **100.00** 45,490,726 **74.96**". RedHerring summed rounded rows. | ❌ fixed: now quotes the document's Total when the table holds only promoter rows (100.00 → 74.96) |
| 9 | DOMS profit rose ~6x in the year before the IPO | p.27 (23): "Profit/(Loss) for the year/period (60.26) **171.40** **1,028.71** 739.06" (FY21, FY22, FY23, H1 FY24). 1,028.71 ÷ 171.40 = 6.0x | ✅ |
| 10 | DOMS: 71% of the issue was an offer for sale | p.73 (69): Offer ₹12,000.00 mn; Offer for Sale ₹8,500.00 mn → 70.8% | ✅ |

## Concall and insider claims

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 11 | Ola: a promoter pledge was disclosed 39 days before a "very optimistic" call | NSE filing 4 Oct 2026 ([PDF](https://nsearchives.nseindia.in/corporate/OLAELECTRIC_04102026180131_Intimation_Press_Release_Ola_Electric_04_Oct.pdf)), Annexure A: "Ola Electric promoter Bhavish Aggarwal has pledged 4.32% stake in the company, to participate in the rights issue … **This pledge is solely to fund his subscription to the issue** … no shares are being sold." Q2 FY27 call held 12 Nov 2026, transcript p.4: "We are looking at a very optimistic scenario for our Auto business." 12 Nov − 4 Oct = 39 days. | ⚠️ timing correct; earlier wording "signals the promoter needs liquidity" was editorial. Now the finding quotes the filing's stated purpose. |
| 12 | Ola: Sep 2025 pledge | NSE filing 10 Sep 2025: pledge over 10,71,70,404 shares (2.43%) "to secure certain debentures issued by the Krutrim Data Centre Private Limited" (converted from a non-disposal undertaking). | ✅ (purpose now quoted) |
| 13 | Ola: cautious/hedging language "up 2.3x since listing" | That figure came from 6 of 10 quarters and a keyword count that treated past or resolved problems as hedging. Re-scored 2026-11-29 (forward uncertainty weighted above problem words; achievements and past problems not counted): Ola's index **fell from 1.33 (Q1–Q2 FY25 average) to 0.84 (Q1–Q2 FY27 average)** per 1,000 words; per quarter Q1 FY25 1.41 … Q2 FY27 0.78. Examples now read as uncertainty, e.g. Q1 FY27 "We will not share a number today."; Q2 FY27 "Whether we launch it in January or March, it might shift by a month or so either way." | ❌ fixed twice (headline now names the averaged quarters, reproducible from the bars) |
| 14 | DOMS hedging "up 2.9x" | Re-scored 2026-11-29: **rose from 0.04 (Q3–Q4 FY24 average) to 1.90 (Q1–Q2 FY27 average)** per 1,000 words. Example (Q2 FY27): "we really can't control the macroeconomic uncertainty and the volatility." | ❌ number changed; docs updated |
| 15a | Ola: Q1 FY26 revenue guidance ₹800–850 cr kept; Q1 FY27 guidance ₹500–550 cr missed | Q4 FY25 call: "we are sharing a revenue forecast of about 800-850 crores" for Q1; Q4 FY26 call: "Looking ahead to Q1 FY27, we expect … consolidated revenue of 500 to 550 crores". Official consolidated results (Aug 2026 filing, p.6, ₹ crore): "Revenue from operations **455** 265 **828** 2,253" for quarters ended Jun 30 2026 / Mar 31 2026 / Jun 30 2025 and FY26. Q1 FY26's 828 also appears in the Jul 2025 filing (cross-checked). | ✅ |
| 15 | DOMS met its revenue-growth and margin guidance | check_promises: 6 resolved, **6 kept** → credibility 100. FY26 revenue growth guided 18–20% (Q4 FY25 call p.8); official consolidated revenue FY26 ₹232,636.52 lakh vs FY25 ₹191,262.81 lakh = **+21.6%**. FY26 EBITDA margin guided 16.5–17.5% and PAT margin ~10% (Q4 FY25 call p.10): investor presentation filed 2 Nov 2026, p.6, FY26 column: EBITDA margin **17.3%**, PAT margin **10.3%**. FY24 EBITDA target 16–17% (Q3 FY24 call p.5) vs **17.7%** (presentation 8 Aug 2025, p.8). | ✅ (was 5 of 6, 83.3; see row 30) |

## Promise outcomes from investor presentations (added 2026-11-29)

Presentation KPI tables are read by position (`parsing/presentation.py`) and must agree across every presentation that repeats a figure; conflicting cells are dropped.

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 24 | Ola: Q1 FY26 guidance of ~65,000 deliveries **kept** | Q4 FY25 call p.3: "about 65,000 deliveries and a gross margin of about 28-30%". Presentations of 6 Nov 2025 (p.4) and 13 Feb 2026 (p.12), Key Operating Metrics: "Deliveries (units) … **68,192**" for Q1 FY26. (Ola's own Jul 2025 deck, p.26, also lists "Deliveries 65,000 68,192".) | ✅ |
| 25 | Ola: Q1 FY26 gross margin guidance 28–30% **missed** | Consolidated "Gross Margin (%)" for Q1 FY26 = **25.8%** in five presentations (e.g. 12 Nov 2026 p.8). Ola's Jul 2025 appendix shows "Gross Margin 28-30% → 26.5%" on its own adjusted basis; either way below 28%. | ✅ |
| 26 | Ola: FY26 target of 3.25–3.75 lakh vehicles **missed** | Q1 FY26 call p.3: "For the whole year of FY26, we are targeting to get to around 3.25 lakh to 3.75 lakh vehicle sales". Presentation 20 May 2026 p.16: Deliveries FY26 **173,794** (= 68,192 + 52,666 + 32,680 + 20,256, checked in code). | ✅ |
| 27 | Ola: second-half FY26 guidance of 100,000 units **missed** | Q2 FY26 call p.10: "the guidance we've given for second half is 100,000 units". Q3 FY26 deliveries 32,680 (13 Feb 2026 p.12) + Q4 FY26 20,256 (20 May 2026 p.16; 7 Aug 2026 p.12) = **52,936**. | ✅ |
| 28 | Ola: "Q4 onwards" gross margin of 36–37% **kept**; Q1 FY27 orders 40–45K **kept** | Q2 FY26 call p.7 → consolidated gross margin Q4 FY26 **38.5%** (12 Nov 2026 p.8; 20 May 2026 p.16). Q4 FY26 call p.7 → orders Q1 FY27 **44,071** (7 Aug 2026 p.12). | ✅ |
| 29 | Ola credibility 63.6 | 11 resolved: kept = Q1 FY26 revenue (₹828 cr, official), Q1 FY26 deliveries, Q4 FY26 gross margin, Q1 FY27 orders, three cell-capacity targets settled by "We achieved commissioning of 6 GWh on time" (Q2 FY27 call p.4); missed = rows 25–27 and Q1 FY27 revenue (₹455 cr vs ₹500–550 cr). 7 ÷ 11 = 63.6. | ✅ |
| 30a | Ola Q2 FY26 "₹100 crore" / "6,000–7,000 units" | Q2 FY26 call p.4 and p.11: answers to analyst questions about BESS ("On BESS, now the commentary on revenue…"): "we should do about a ₹100 crore revenue, which means about 7,000-8,000 products sold" and "that is about 6,000-7,000 units next quarter". These are guidance for the home-battery product, not company volume. Now tagged scope **BESS**, never settled with company totals, and merged into one volume promise. | ❌ fixed |
| 30 | DOMS: Uniclan "8–9% EBITDA margin" no longer counted as missed | The Q1 FY26 sentence says "the Company doing about 8-9% EBITDA margin for the full year"; it doesn't name Uniclan, and the only matching later figure is "Uniclan's … EBITDA margins were close to 6.3%". A figure about a named entity can't settle a sentence that doesn't name it, so the promise is now `unverified`, with the reason given. The earlier "missed" relied on context outside the sentence. Also dropped: a Q2 FY26 restatement of FY26 guidance that had been scored as a new promise. | ⚠️ changed on purpose (precision over volume) |

## Say vs do severities (added 2026-11-29)

Promoter sales also list the NSE bulk/block deals in the period and quote the company's or promoter's stated reason; a specific purpose (loan, debt, pledges, tax) caps the severity at MEDIUM.

Rules are in `analysis/say_vs_do.py::severity_for`; the promoter-group share counts come from each shareholding filing's XBRL.

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 31 | Ola, Dec 2025 quarter: **shares sold, reason stated** (MEDIUM) | Shareholding XBRL: promoter-group shares 1,622,332,351 → 1,525,871,897, no dilution (2.19 pp). NSE bulk deals: Bhavish Aggarwal sold 26,256,748 (16 Dec 2025, avg ₹34.99), 41,903,706 (17 Dec, ₹33.96), 28,300,000 (18 Dec, ₹31.90); total 96,460,454 = the fall in promoter-group shares. Company statement filed 16 Dec 2025: "Ola Electric founder-promoter has undertaken a one-time, limited monetisation of a small portion of his personal stake to fully repay a promoter level loan amounting to INR 260 crore." (18 Dec: "solely to repay a promoter-level loan of approximately ₹260 crore fully and to release all 3.93% shares previously pledged".) | ⚠️ was HIGH without the reason; now MEDIUM with it quoted |
| 32 | Ola, Jun 2026 and Nov 2026 stake falls: **dilution, not selling** (LOW) | Promoter-group shares unchanged (1,525,871,897) while total shares rose to 4,628,408,313 (the Aug 2026 presentation, p.5, reports "a ₹780 crore Qualified Institu[tional placement]" completed that quarter); then 1,525,871,897 → 1,624,086,172 shares (more, not fewer) while total rose to 4,998,680,978 (the Oct 2026 pledge filing says the pledge funds the promoter's subscription to a rights issue). | ✅ |
| 33 | Ola pledges Sep 2025 and Oct 2026: **explained by filing** (LOW) | Each filing states a purpose, quoted in full (row 11, row 12). LOW means "a purpose is stated"; it is not a judgement that the purpose is harmless. | ✅ |
| 34 | DOMS: FILA (foreign promoter) sales | Dec 2024 quarter: 45,490,726 → 42,717,319 promoter shares (4.57 pp) = NSE bulk deals 19 Dec 2024 (1,386,704 at ₹2,879.12 + 1,386,703 at ₹2,879.47). FILA press release filed by DOMS 18 Dec 2024: "The Placement is aimed at increasing the Company's free float, help enhancing its shares' liquidity…" (a general aim → stays **HIGH**). Jun 2026 quarter: 42,717,319 → 38,469,135 (7.00 pp) = bulk deals 17 Jun 2026 (2,340,184 at ₹2,200.55 + 1,908,000 at ₹2,200.07); FILA press release 18 Jun 2026: "The net proceeds of the Placement will primarily be allocated to further optimize its capital structure, deleverage…" (specific → **MEDIUM**). | ✅ |

## v2 verdicts and unseen companies (added 2026-11-29)

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 35 | Ola guidance "Unreliable: met 7 of 11; misses fell short by 28% on average; volume targets ~47% below" | Misses (rows 25–27, 15a): gross margin 28% → 25.8% (7.9% short); FY26 vehicles 325,000 → 173,794 (46.5%); H2 FY26 100,000 → 52,936 (47.1%); Q1 FY27 revenue ₹500 cr → ₹455 cr (9.0%). Mean 27.6% → "28%"; volume mean (46.5 + 47.1) / 2 = 46.8% → "about 47%". Rule: misses averaging ≥25% over 2+ misses = Unreliable. | ✅ |
| 36 | Swiggy has no promoter; promoter checks not applicable | Prospectus (Nov 2024) cover p.1: "OUR COMPANY DOES NOT HAVE AN IDENTIFIABLE PROMOTER". The table on p.23 is "Aggregate pre-Offer and post-Offer shareholding of the Selling Shareholders" (Accel, Elevation, Coatue…): 63.55% → 52.97%, now reported as existing investors selling, not promoters. | ❌ fixed (was "promoter stake falls 63.55% → 52.97%") |
| 37 | Swiggy related-party transactions ₹241 cr (2% of revenue), no flag | Prospectus p.26: "Total related party transactions (A) … 2,411.15" (₹ million, Fiscal 2024); "Revenue from operations (B) 112,473.90"; "Total related party transactions to revenue from operations 2.14". | ❌ fixed (was ₹11,730 cr, 104%, HIGH: the sum included the revenue row and rows below the total) |
| 38 | Swiggy IPO money "As promised": ₹4,135 cr spent of the planned uses as of Sep 30, 2026 | Monitoring agency report (quarter ended Sep 30, 2026, swiggy.com), p.8: rows 164.8 / 755.4 / 423.3 / 703.4 / 1,115.3 / 1,196.782 (revised = planned for every object), used 164.8 + 669.436 + 209.586 + 693.759 + 1,115.3 + 1,142.055 = 3,994.9, plus a seventh row of 140.018 (fully used) = 4,135.0. | ❌ fixed (was "Mostly changed 33%": object 2 and its sub-items (a)/(b) were both counted) |

## IPO money claims

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 16 | Ola: "₹0 of the ₹1,228 cr cell-plant capex used; 46% of general-purpose money used vs 7% of the stated objects" | True **as of Dec 31, 2024** (Reg 32 statement filed 7 Feb 2025, p.2–3: capex "1,227.64 Nil"; GCP "1,297.42 599.50"). But the money trail was using that stale statement while monitoring agency reports existed up to **Sep 30, 2026**. | ❌ stale; trail now uses the latest report (below) |
| 17 | Ola: as of Sep 30, 2026, ₹5,138.6 cr of ₹5,275.1 cr net proceeds used (97%), and the plan was changed after listing | Monitoring agency report (ICRA, quarter ended Sep 30, 2026; fixture `tests/fixtures/monitoring/ola_ipo_qip_2026-09-30.pdf`), p.6: revised allocations total 5,275.060; p.7 row 1 (cell-plant capex) "NIL - - - -"; p.8: row 2 debt "800.000 … 800.000"; row 3 R&D "930.000 912.481 14.558 **927.039** 2.961"; row 4 organic growth "1300.640 … **1178.433**"; row 5 GCP "1374.420 … **1373.412**"; p.9 row 6 (new: repayment of subsidiary debt) "870.000 … **859.707**". Sum used = 5,138.591. | ✅ |
| 18 | DOMS: 100% of net proceeds used by Jun 30, 2026 | Monitoring agency report (CRISIL, quarter ended Jun 30, 2026): plant "2,800.00 … 2,800.00 -"; GCP "527.24 … 527.24 -" (₹ million). | ✅ |
| 17a | Ola: where the cell-plant money went, and who approved it | Same report, p.5–6, "Comments of the Board": "INR 1,227.641 crore allocated out of Object 1 to Object 4, 5 and 6"; object 4 (organic growth) "INR 850.640 crore allocated out of Object 1 and INR 100.00 allocated out of Object 3"; object 5 (GCP) "INR 77.00 crore allocated out of Object 1"; object 6 "Repayment or prepayment, in full or part, of the indebtedness incurred the Company and/or its subsidiaries": "INR 300.00" from object 1 and "INR 570.000 crore" from object 3. Footnote: "As per the AGM notice held on 22nd August 2025 and postal ballot (remote e-voting) on April 22, 2026". Flows reconcile: 850.64 + 77 + 300 = 1,227.64; 100 + 570 = 670 = 1,600 − 930. Object 1 is described as expanding the cell plant "from 5GWh to 6.4GWh" (phase 2). | ✅ (object 6 was shown as "object no. 6" before; now named, with the moves and the approval) |
| 19 | ideaForge: 100% of IPO net proceeds used by Jun 30, 2025 | Monitoring agency report (quarter ended Jun 30, 2025) p.6: rows 50.00 / 135.00 / 40.00 / 0.16 all fully used; "Total 225.16 216.16 9.00 225.16 Nil". Later reports cover the 2026 QIP only. | ✅ |

## Backtest claims

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 20 | 22 IPOs used out of 45 candidates; Spearman ρ = −0.17 | `data/backtest/results.csv`, `summary.json`; ρ recomputed from the CSV: −0.17 (n = 22) | ✅ |
| 21 | Buckets: low (<25) n=6, median −32 pp; mid n=12, −14 pp; high (≥50) n=4, −67 pp | `summary.json` (computed in code) | ✅ |
| 22 | DOMS beat the Nifty by 168 pp | Offer price ₹790 (prospectus cover); close ₹2,282.90 (NSE bhavcopy 27 Nov 2026) → +189.0%; Nifty 50 from listing day (20 Dec 2023) to 27 Nov 2026 +21.1% → +167.9 pp | ✅ |
| 23 | IRM Energy (risk 0) trailed the Nifty by 87 pp | Offer ₹505 → close ₹247.51 → −51.0%; Nifty +35.8% over the same period → −86.8 pp | ✅ |

## Scores shown in the README / card (computed, re-run 2026-11-29)

| Company | Risk score | Credibility | Promises (kept / missed / pending / unverified) | Money trail as of |
|---|---|---|---|---|
| Ola Electric | 36 | 63.6 (7 of 11) · verdict Unreliable | 7 / 4 / 1 / 5 | Sep 30, 2026 (97% used) |
| Hyundai | 75 | not scored (0 resolved) | 0 / 0 / 3 / 1 | n/a (100% offer for sale) |
| ideaForge | 49 | not scored (1 resolved) | 1 / 0 / 0 / 1 | Jun 30, 2025 (100% used) |
| DOMS | 61 | 100 (6 of 6) | 6 / 0 / 5 / 15 | Jun 30, 2026 (100% used) |

Report-card timing on the bundled snapshot / warm cache (local, Apple Silicon): Ola 0.4 s, Hyundai 0.1 s, ideaForge 0.3 s, DOMS 0.7 s. Hosted (Render free plan, commit e6c8a3b, over MCP from India, 2026-11-29): Ola 12.4 s, Hyundai 14.7 s, ideaForge 17.1 s, DOMS 23.4 s, all served from the bundled snapshot with identical results. CI (`docker` workflow, NSE blocked): 8–17 s.

## What could not be verified

- **Hyundai transcripts Q3 FY25–Q4 FY26**: NSE has only cover letters pointing to Hyundai's website, which doesn't expose the PDFs at a guessable URL. Those quarters aren't analysed, and the tool says so.
- **Promise outcomes still unverified**: capex (not in quarterly results or presentation tables; the half-yearly cash-flow statement isn't parsed), capacity in pens/pencils/vehicles per day (not in tables), market share (only settled when a later call states it for the same market), and product-level targets (filings report company totals). Each unverified promise lists the sources checked.
- **ideaForge results filed 2 Nov 2026 (Q2 FY27)**: the text layer is garbled and OCR finds no readable table, so the newest ideaForge results used are for the quarter ended Jun 30, 2026. The card's "data as of" line says so.
- **Several results filings** (some Hyundai and ideaForge quarters) are scanned images; OCR reads most but not all.
