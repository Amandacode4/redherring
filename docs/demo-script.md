# RedHerring demo: 90-second script

Setup before recording: Claude Desktop with RedHerring connected (see [testing-in-claude.md](testing-in-claude.md)), a fresh chat, and the cache warmed by running `company_report_card` once each for OLAELEC, HYUNDAI, IDEAFORGE and DOMS (under a second each once warm). Every number below is verified in [fact-check.md](fact-check.md) (rows in brackets).

| Time | On screen | Say |
|---|---|---|
| 0:00–0:10 | README header | "An Indian IPO prospectus runs to 400–500 pages, and then come years of earnings calls. RedHerring reads all of it and shows what the prospectus hid, what management promised, and whether insiders' actions match their words, with a source for every claim." |
| 0:10–0:35 | Type: *"Where did Ola Electric's IPO money go?"* | "Ola raised money in 2024 to expand its cell plant: ₹1,228 crore. As of September 2026 that line is zero. RedHerring reads the monitoring agency report and shows where it went: ₹851 crore to 'organic growth', ₹300 crore to a new debt-repayment object, ₹77 crore to general purposes. It quotes the approval too: an AGM notice in August 2025 and a postal ballot in April 2026." Click the citation; the report opens at page 5. [17, 17a] |
| 0:35–0:55 | Type: *"Give me a report card on Ola Electric"*; the card renders | "Did management deliver? Seven of eleven checkable promises kept, so credibility is 64. The misses are concrete: a full-year target of 3.25 lakh vehicles against 1.74 lakh delivered, read from the company's own investor presentations. Say vs do separates selling from dilution: promoter shares were sold in one quarter; later drops were new shares being issued. And the top line says how fresh the data is." [24–29, 31–32] |
| 0:55–1:12 | Type: *"Scan Hyundai Motor India's prospectus for red flags"* | "On the prospectus side: Hyundai's IPO was 100% offer for sale, so the company got no new money, and outstanding litigation is about half its net worth: ₹6,243 crore across 1,199 cases. The model never invents a number; tables are read in code." [3, 5, 6] |
| 1:12–1:30 | README backtest chart | "I also backtested the risk score on 22 IPOs. It does **not** predict returns, and the README says so. This is a tool for asking better questions, not for picking stocks. Not investment advice." [20–21] |

Recording tips: 1080p, hide the bookmarks bar, zoom Claude to 110%, and keep each answer on screen for two seconds before moving on. Take a 30-second GIF of the 0:10–0:55 segment for the README.
