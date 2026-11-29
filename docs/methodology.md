# How RedHerring reaches its verdicts

RedHerring answers four questions about an Indian listed company. Each answer is a label on a fixed scale, chosen by the rules below. The rules are written in code (`src/redherring/analysis/verdicts.py`), covered by tests, and repeated in every report card's `notes`. No AI model picks a label or invents a number. The model only reads text, and every number is computed in code from the filings.

**This is not investment advice.** The verdicts describe what the filings show and how much weight to give management's statements. They never say whether to buy, sell or hold anything.

## Words used below

- **Promoter**: the founder, family or parent company that controls the business.
- **Offer for sale (OFS)**: existing shareholders selling their shares in the IPO. That money goes to them, not to the company.
- **Pledge**: shares used as collateral for a loan.
- **Monitoring agency**: an independent agency that reports every quarter on how the IPO money is being spent.
- **Guidance**: a target that management states on an earnings call, such as "revenue of ₹800 crore next quarter".
- **Related party**: a person or firm linked to the company, such as a director, promoter or sister company.

## 1. Can you trust management's guidance?

Scale: **Reliable / Mixed / Unreliable / Not enough history**

RedHerring collects every quantified target management stated on an earnings call. It then checks each one against what actually happened, in this order: official results, then the company's investor presentations, then what management reported on later calls. Only targets whose outcome is known count: *kept*, *missed*, or *dropped* (never mentioned again).

- **Not enough history**: fewer than 4 targets can be checked so far.
- **Reliable**: at least 75% of checkable targets were met, and the misses fell short by 10% or less on average.
- **Unreliable**: fewer than half were met, or the misses fell short by 25% or more on average (across at least 2 misses).
- **Mixed**: anything in between.

**Guidance gap** is the average shortfall on missed targets, as a percentage of the target. Example: a target of 100,000 units against 52,936 delivered is a 47% shortfall. When one kind of target was missed at least twice, the card gives a rule of thumb, e.g. "their volume targets have come in about 47% below what they said".

The score below the verdict is the share of checkable targets met, e.g. 63.6/100 = 7 of 11.

## 2. Did the IPO money go where they said?

Scale: **As promised / Partly changed / Mostly changed / Not applicable / Not enough data**

The prospectus lists the "objects of the issue", meaning what the money raised will be spent on. The latest monitoring agency report, or the company's own statement of deviation, shows the current plan and the amount spent so far.

- **Moved** = the total amount cut from the prospectus's objects, as a percentage of the money planned.
- **As promised**: under 5% moved.
- **Partly changed**: 5% to 25% moved.
- **Mostly changed**: 25% or more moved.
- **Not applicable**: the whole IPO was an offer for sale, so the company raised no money.
- **Not enough data**: no readable utilisation report.

The reason names the biggest change, and says whether the report cites shareholder approval for it.

## 3. Are insiders' actions consistent with their words?

Scale: **Consistent / Some concerns / Major concerns / Not applicable / Not enough data**

RedHerring looks for confident statements on earnings calls made within 90 days of promoter actions: the promoter stake falling, shares being pledged, or shares being sold. Each finding gets a severity from these rules:

- **High**:
  - a pledge invoked by the lender;
  - a promoter sale of 2% or more of the company with no specific reason stated.
- **Medium**:
  - a sale whose company statement or promoter press release gives a specific purpose (repaying a loan or debt, releasing pledges, paying tax). It is still a sale, and the reason is quoted.
  - a pledge with no stated purpose;
  - a sale of 0.25% to 2%.
- **Low**:
  - a stake that fell only because new shares were issued (dilution, not selling);
  - a pledge whose filing states a purpose.

The verdict is **Major concerns** if any finding is high, **Some concerns** if the worst is medium, and **Consistent** otherwise. If the company has no identifiable promoter (Swiggy, Zomato/Eternal, Paytm and others), the verdict is **Not applicable**: there is no founder or parent whose selling could be tracked.

Where NSE bulk-deal data is available, sales are matched to the deals: date, seller, shares and price.

## 4. How risky did the IPO prospectus look?

Scale: **Low / Moderate / High**

Eight checks run on the offer document:
1. profit without operating cash
2. a jump in results just before the IPO
3. a large offer for sale
4. a promoter stake drop
5. debt against use of proceeds (skipped for lenders)
6. customer or supplier concentration
7. related-party transactions against revenue
8. contingent liabilities and litigation against net worth

Each flag adds points: high 25, medium 12, low 5, capped at 100. A score under 25 is **Low**, under 50 is **Moderate**, and 50 or more is **High**. The reason lists the top two flags in plain words.

Rules that keep this fair:
- If the company has no identifiable promoter, the promoter-drop check is skipped. Investors selling through the offer for sale are reported instead.
- Related-party severity uses **transactions only**, never period-end balances. A total that RedHerring estimated by adding up rows is never rated high; only the table's own stated total can be.

## What it doesn't do

- **Read between the lines.** Promise extraction is pattern-based: it catches quantified targets and misses vague ones.
- **Predict returns.** The backtest in the README shows the risk score doesn't.
- **Settle every target.** Capex, plant capacity and market share are rarely reported in tables, so those promises often stay *unverified*. Each one lists the sources checked.
