# RedHerring demo: 90-second script

Setup before recording: Claude Desktop with RedHerring connected (see [testing-in-claude.md](testing-in-claude.md)), a fresh chat, and the cache warmed by running `company_report_card` once each for OLAELEC, HYUNDAI, IDEAFORGE and DOMS. Every number below is verified in [fact-check.md](fact-check.md).

| Time | On screen | Say |
|---|---|---|
| 0:00–0:10 | README header | "An Indian IPO prospectus runs to 400–500 pages, and then come years of earnings calls. RedHerring reads all of it and shows what the prospectus hid, what management promised, and whether insiders' actions match their words, with a source for every claim." |
| 0:10–0:28 | Type: *"Scan Hyundai Motor India's prospectus for red flags"* | "It pulls the prospectus from SEBI and reads the tables in code; the model never invents a number. Hyundai's IPO was 100% offer for sale, so the company got no new money, and outstanding litigation is about half its net worth: ₹6,243 crore across 1,199 cases." Click a citation; it opens the filing at that page. |
| 0:28–0:45 | Type: *"Did DOMS keep its promises?"* | "It pulls quantified guidance out of every earnings call and checks it against what management reported later, with both quotes side by side. DOMS kept five of six, so its credibility score is 83. For Ola there's only one promise with a known outcome, so RedHerring refuses to score it." |
| 0:45–1:12 | Type: *"Give me a report card on Ola Electric"*; the card renders | "The report card. Where the IPO money went, as of September 2026: 97% used, but the plan changed after listing. The ₹1,228 crore cell-plant budget was cut to zero and the money moved to other uses. Say vs do: a promoter pledge 39 days before a 'very optimistic' call, and RedHerring quotes the filing's own explanation: to fund a rights-issue subscription, no shares sold." |
| 1:12–1:30 | README backtest chart | "I also backtested the risk score on 22 IPOs. It does **not** predict returns, and the README says so. This is a tool for asking better questions, not for picking stocks. Not investment advice." |

Recording tips: 1080p, hide the bookmarks bar, zoom Claude to 110%, and keep each answer on screen for two seconds before moving on. Take a 30-second GIF of the 0:45–1:12 segment for the README.
