# Where RedHerring's data comes from

RedHerring identifies itself honestly in every request: `User-Agent: RedHerring/0.2 (filings research tool; +https://github.com/Amandacode4/redherring)`. It uses only official, public pages, rate-limited per host. It never uses proxies, never spoofs a browser and never tries to get past bot protection. If a source refuses, RedHerring skips it, uses the next one, and says so in the response.

## What answers an honest client (tested 2026-11-29)

The hidden `/diagnostics` endpoint on the server runs the same probes from wherever the server is hosted.

| Source | From a home connection | From Render | Used for |
|---|---|---|---|
| SEBI public-issue filings (`sebi.gov.in`) | ✅ | ✅ (prospectus fetches work there) | DRHP / RHP / prospectus PDFs |
| Company websites (investor-relations pages) | ✅ Swiggy, Ola Electric, Hyundai, LIC… | expected ✅ (ordinary websites) | Transcripts, results, investor presentations, shareholding patterns, monitoring agency reports |
| `bseindia.com` home page | ✅ | – | nothing useful by itself |
| BSE API (`api.bseindia.com`: announcements, company profile, search) | ❌ 403 "Access Denied" | ❌ | not used |
| NSE (`nseindia.com`, `nsearchives.nseindia.com`) | ❌ times out | ❌ (403 to cloud IPs) | not contacted live; bundled snapshot / earlier cache only |

Until November 2026 RedHerring sent a browser User-Agent and could read NSE from a home connection. Since switching to the honest one, NSE no longer answers from anywhere. NSE's earlier data (announcements, shareholding history, bulk deals) is still used where it's in the local cache or the bundled snapshot for the four demo companies. `REDHERRING_TRY_NSE=1` re-enables live NSE requests (still with the honest UA).

## The source chain per document type

| Document | Tried in order |
|---|---|
| Prospectus / DRHP / RHP | SEBI → user-supplied PDF (`pdf_path`) |
| Earnings-call transcripts | company website → NSE (cache/snapshot) |
| Quarterly results, investor presentations | company website → NSE (cache/snapshot) |
| Shareholding patterns, pledges, bulk deals | NSE (cache/snapshot); company website for shareholding PDFs (listed, not yet parsed) |
| Monitoring agency reports, deviation statements | company website → NSE (cache/snapshot) |

- **Joining sources.** A company is found by name or NSE symbol in NSE's equity list (bundled), which gives its ISIN. Its official website comes from the offer document's cover page: the address matching the company's name, otherwise the first address before the lead managers / registrar block. Registrars, banks and lead managers are excluded. RedHerring only crawls that domain and its subdomains (e.g. `cdn.olaelectric.com`), up to 25 pages.
- **De-duplication.** The same filing found on several sources is kept once (same URL, or same type and file name). Transcripts are de-duplicated by quarter.
- **Citations.** Every citation names its source: SEBI, NSE, BSE or "company website (domain)".
- **Renamed companies.** SEBI's offer documents carry the name at IPO time. A short documented list maps renamed companies to their former names (e.g. Eternal → Zomato).

## Known gaps

- Promoter shareholding history, pledges and bulk deals come only from NSE, so for companies outside the bundled snapshot the say-vs-do check usually has no data and says "Not enough data". Shareholding-pattern PDFs on company websites are found, but not parsed yet.
- Some investor-relations pages are built with JavaScript. They show no links in the HTML, so nothing is found there, and the response says so.
