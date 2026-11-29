# Fact-check of headline claims

Every claim used in the README, the demo script or the report card, checked against the source filing. Page numbers are **PDF page (printed page)**. Amounts in filings are ₹ million unless stated; RedHerring converts to ₹ crore (÷10). Checked 2026-11-28 against the cached filings in `data/cache/`.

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
| 13 | Ola: cautious/hedging language "up 2.3x since listing" | That figure came from 6 of 10 quarters (4 transcripts weren't parsed) and a keyword count that treated "challenges are now behind us" as hedging. With all 10 quarters and the revised scorer: **rose from 1.4 to 2.2** per 1,000 words (average of first two vs last two quarters, Q1 FY25–Q2 FY27). | ❌ fixed (parser + scorer); docs updated |
| 14 | DOMS hedging "up 2.9x" | With the revised scorer and all 12 quarters: **rose from 0.4 to 3.8** per 1,000 words (Q3 FY24–Q2 FY27). Example (Q2 FY27): "we really can't control the macroeconomic uncertainty and the volatility." | ❌ number changed; docs updated |
| 15a | Ola: Q1 FY26 revenue guidance ₹800–850 cr kept; Q1 FY27 guidance ₹500–550 cr missed | Q4 FY25 call: "we are sharing a revenue forecast of about 800-850 crores" for Q1; Q4 FY26 call: "Looking ahead to Q1 FY27, we expect … consolidated revenue of 500 to 550 crores". Official consolidated results (Aug 2026 filing, p.6, ₹ crore): "Revenue from operations **455** 265 **828** 2,253" for quarters ended Jun 30 2026 / Mar 31 2026 / Jun 30 2025 and FY26. Q1 FY26's 828 also appears in the Jul 2025 filing (cross-checked). | ✅ |
| 15 | DOMS met most of its revenue-growth / EBITDA-margin guidance | check_promises: 6 resolved promises, 5 kept, 1 missed → credibility 83.3. E.g. FY26 revenue growth guided ~18% (Q4 FY25 call); official consolidated revenue FY26 ₹232,636.52 lakh vs FY25 ₹191,262.81 lakh (consolidated results: FY26 in the Aug and Nov 2026 filings, FY25 in the Aug 2025 and Jan 2026 filings) = **+21.6%**. Missed: Uniclan EBITDA margin "8-9% for the full year" (Q1 FY26) vs "EBITDA margins were close to 6.3%" (Q4 FY26). | ✅ |

## IPO money claims

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 16 | Ola: "₹0 of the ₹1,228 cr cell-plant capex used; 46% of general-purpose money used vs 7% of the stated objects" | True **as of Dec 31, 2024** (Reg 32 statement filed 7 Feb 2025, p.2–3: capex "1,227.64 Nil"; GCP "1,297.42 599.50"). But the money trail was using that stale statement while monitoring agency reports existed up to **Sep 30, 2026**. | ❌ stale; trail now uses the latest report (below) |
| 17 | Ola: as of Sep 30, 2026, ₹5,138.6 cr of ₹5,275.1 cr net proceeds used (97%), and the plan was changed after listing | Monitoring agency report (ICRA, quarter ended Sep 30, 2026; fixture `tests/fixtures/monitoring/ola_ipo_qip_2026-09-30.pdf`), p.6: revised allocations total 5,275.060; p.7 row 1 (cell-plant capex) "NIL - - - -"; p.8: row 2 debt "800.000 … 800.000"; row 3 R&D "930.000 912.481 14.558 **927.039** 2.961"; row 4 organic growth "1300.640 … **1178.433**"; row 5 GCP "1374.420 … **1373.412**"; p.9 row 6 (new: repayment of subsidiary debt) "870.000 … **859.707**". Sum used = 5,138.591. | ✅ |
| 18 | DOMS: 100% of net proceeds used by Jun 30, 2026 | Monitoring agency report (CRISIL, quarter ended Jun 30, 2026): plant "2,800.00 … 2,800.00 -"; GCP "527.24 … 527.24 -" (₹ million). | ✅ |
| 19 | ideaForge: 100% of IPO net proceeds used by Jun 30, 2025 | Monitoring agency report (quarter ended Jun 30, 2025) p.6: rows 50.00 / 135.00 / 40.00 / 0.16 all fully used; "Total 225.16 216.16 9.00 225.16 Nil". Later reports cover the 2026 QIP only. | ✅ |

## Backtest claims

| # | Claim | Source and exact figure | Result |
|---|---|---|---|
| 20 | 22 IPOs used out of 45 candidates; Spearman ρ = −0.17 | `data/backtest/results.csv`, `summary.json`; ρ recomputed from the CSV: −0.17 (n = 22) | ✅ |
| 21 | Buckets: low (<25) n=6, median −32 pp; mid n=12, −14 pp; high (≥50) n=4, −67 pp | `summary.json` (computed in code) | ✅ |
| 22 | DOMS beat the Nifty by 168 pp | Offer price ₹790 (prospectus cover); close ₹2,282.90 (NSE bhavcopy 27 Nov 2026) → +189.0%; Nifty 50 from listing day (20 Dec 2023) to 27 Nov 2026 +21.1% → +167.9 pp | ✅ |
| 23 | IRM Energy (risk 0) trailed the Nifty by 87 pp | Offer ₹505 → close ₹247.51 → −51.0%; Nifty +35.8% over the same period → −86.8 pp | ✅ |

## Scores shown in the README / card (computed, re-run 2026-11-28)

| Company | Risk score | Credibility | Money trail as of |
|---|---|---|---|
| Ola Electric | 36 | not scored (3 resolved promises: 2 kept, 1 missed) | Sep 30, 2026 (97% used) |
| Hyundai | 75 | not scored (0 resolved) | n/a (100% offer for sale) |
| ideaForge | 49 | not scored (1 resolved) | Jun 30, 2025 (100% used) |
| DOMS | 61 | 83.3 (5 of 6 kept) | Jun 30, 2026 (100% used) |

## What could not be verified

- **Hyundai transcripts Q3 FY25–Q4 FY26**: NSE has only cover letters pointing to Hyundai's website, which doesn't expose the PDFs at a guessable URL. Those quarters aren't analysed, and the tool says so.
- **Promise outcomes beyond revenue**: only consolidated revenue is read from results filings. Margin, capacity and volume promises rely on what management states on later calls, so many Ola promises stay `unverified`. Several results filings (Ola Nov 2026; Hyundai; ideaForge) are scanned images without text and can't be read.
