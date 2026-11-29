# Coverage: 12 companies outside the demo set

Every tool was run on 12 well-known listed companies with `scripts/coverage.py` (raw results: `data/coverage/results.json`). The run was local, on 2026-11-29, with an honest User-Agent, so NSE and BSE were unavailable, as they are on the hosted server (see [sources.md](sources.md)). "First run" is the first-ever analysis: downloads, parsing, website crawl. "Repeat" is with everything cached.

**Result: 12 of 12 run without errors.**
- Prospectus: found and scanned for all 12.
- Earnings calls and IPO-money reports: read for 5 (Swiggy, Paytm, Honasa, Bharti Hexacom, Hyundai*), whose own websites publish them.
- Insiders: answered for none outside the demo snapshot. Promoter shareholding and pledges come only from NSE, so the verdict says "Not enough data", or "Not applicable" for the three companies without a promoter.

| Company | Type | First run | Repeat | Sources that answered | Verdicts (guidance · money · insiders · prospectus) | Known issues |
|---|---|---|---|---|---|---|
| Swiggy | no promoter | 36 s* | 2 s | SEBI; swiggy.com (31 transcript links, 18 results, 4 monitoring reports) | Not enough history · **As promised** · Not applicable · Low | Swiggy gives almost no numeric guidance (1 target found) |
| Zomato / Eternal | no promoter, renamed | 235 s | – | SEBI (found under "Zomato Limited") | Not enough history · Not enough data · Not applicable · Low | zomato.com's investor pages exposed no filings to our reader |
| Paytm (One 97) | no promoter | 192 s | 36 s | SEBI; paytm.com (5 transcripts, 15 presentations, monitoring/deviation reports) | Not enough history · Not enough data · Not applicable · Low | IPO-money reports listed but not matched to the 2021 objects |
| Nykaa (FSN) | founder-promoter | 43 s | 9 s | SEBI | Not enough history · Not enough data · Not enough data · High | nykaa.com returns 403 to automated readers; promoter table not read |
| LIC | PSU insurer | 65 s | 21 s | SEBI | Not enough history · Not enough data · Not enough data · Moderate | 100% offer for sale not detected (OFS check skipped); licindia.in slow, no filings found |
| Hyundai Motor India | MNC parent | 512 s* | 16 s | SEBI; NSE snapshot (demo company) | Not enough history · Not applicable · Not enough data · High | Website transcripts partly mislabelled before the fix (meeting notices) |
| Bajaj Housing Finance | lender | 14 s | 21 s | SEBI | Not enough history · Not enough data · Not enough data · Low | Website not identified from the cover page |
| Tata Technologies | group company | 14 s | 19 s | SEBI | Not enough history · Not enough data · Not enough data · High | tatatechnologies.com returns 403; 100% OFS not detected |
| Honasa (Mamaearth) | founder-led | 130 s | 18 s | SEBI; honasa.in (14 transcripts, 48 results, 10 monitoring reports) | Not enough history · **As promised** · Not enough data · Low | 5 targets found, none settled yet |
| IREDA | PSU lender | 1,879 s* | 82 s | SEBI; ireda.in (46 results) | Not enough history · Not enough data · Not enough data · High | No transcripts on the site |
| Waaree Energies | manufacturer | 89 s | 17 s | SEBI | Not enough history · Not enough data · Not enough data · Moderate | waaree.com exposed no filings; promoter table not read |
| Bharti Hexacom | telecom, all OFS | 91 s | 18 s | SEBI; bhartihexacom.in (2 transcripts, shareholding PDFs) | Not enough history · Not applicable · Not enough data · High | Only 2 transcripts on the site |

\* The first run used code from before two fixes: the OCR retry on every results letter (IREDA 31 minutes, Hyundai 8.5 minutes) and the website picker. With the current code, a first-time Swiggy report card takes 187 s locally, with peak memory of 370 MB.

## On Render (free plan, 512 MB, ~0.1 CPU)

- **Demo companies** (bundled snapshot): 8–12 s for a report card from a fresh container (checked by the `docker` CI job on every push).
- **Swiggy from scratch**:
  - The background-job flow worked: "processing" replies showed the steps done.
  - The prospectus took ~240 s to download and read, against 26 s on a laptop.
  - At ~440 s the instance restarted while reading results filings with OCR: it ran out of memory.
  - Locally, peak memory is 370 MB with full OCR, 270 MB with the lighter server settings now in the Dockerfile (200 dpi, max 6 pages per document), and 189 MB with no OCR.
  - The lighter settings were pushed (b2edadd), but Render hadn't deployed them by the end of this run, so the hosted Swiggy timing is still to be confirmed.

## Systematic bugs found and fixed in this run

1. **Older SEBI filings use relative PDF links** (Paytm, Nykaa: "could not download"). Now joined to sebi.gov.in.
2. **The website picker** missed domains that don't share a word with the legal name (paytm.com, nykaa.com, licindia.in) and addresses broken across lines (Hyundai). It now uses the company's contact block before the lead managers, and drops truncated addresses.
3. **Companies without a promoter** (Swiggy, Zomato, Paytm) had their investors' selling-shareholder table read as "promoter stake falls". The promoter checks are now "Not applicable" with the reason.
4. **Related parties**: Swiggy showed ₹11,730 cr (104% of revenue, HIGH). That figure summed the table's own revenue row and the rows below its total. It now uses the stated total (₹241 cr, 2%) and keeps balances separate.
5. **Lenders** (Bajaj Housing Finance) were flagged for high debt. The check is skipped: borrowing to lend is their business.
6. **Renamed companies**: Eternal's IPO was filed as Zomato. SEBI is now also searched by the former name.
7. **Objects split into sub-items** (Swiggy's dark stores (a)/(b)) were counted twice, shifting every row of the money trail. Swiggy showed "Mostly changed (33%)" when every object matches its plan.
8. **OCR on clean covering letters** cost minutes per filing and pushed memory to 504 MB. OCR is now retried only for garbled text layers.
9. **One slow page or one 403 page** marked a whole website as down (LIC, Swiggy). Now it takes three refusals.
10. **The bundled snapshot never contained NSE's company list**, so the hosted server couldn't find companies outside the demo set once NSE stopped answering.

## Still open

- **Insider verdict outside the demo set.** Promoter shareholding, pledges and bulk deals come only from NSE. Shareholding-pattern PDFs on company websites are found, but not parsed yet.
- **Promoter table not read** (Nykaa, Waaree, LIC, Tata Technologies), and **100% offer for sale not detected** for LIC and Tata Technologies. These prospectus layouts differ from the ones the parser knows, so the checks are skipped with a reason, not guessed.
- **Contingent liabilities** are flagged HIGH for 6 of 12 companies. Each is a real number from the prospectus, but the check compares claims against net worth, and large established companies (LIC, Bharti Hexacom) often carry big disputed tax demands. Treat it as "read this section", not as a verdict.
- **Some company sites** block automated readers (Nykaa, Tata Technologies) or show no links without JavaScript (Zomato, Waaree). The response says so.
