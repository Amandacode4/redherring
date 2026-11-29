# Testing RedHerring inside Claude Desktop

About 10 minutes. You check (1) that the tools load, (2) that the visual report card renders, and (3) that the numbers match `docs/fact-check.md`. Report back with the checklist at the end.

## 1. Before you start

```bash
cd ~/Desktop/redheering/redherring
git pull
uv sync
uv run pytest -q                     # expect all tests passing
```

Warm the cache so the demo is fast (each command takes ~10–60 s the first time):

```bash
for c in OLAELEC HYUNDAI IDEAFORGE DOMS; do
  uv run python -c "from redherring.report_card import company_report_card as r; print('$c', r('$c').status)"
done
```

## 2. Check the Claude Desktop config

RedHerring was added to `~/Library/Application Support/Claude/claude_desktop_config.json` on Nov 28 (backup: `claude_desktop_config.json.bak-redherring`). Confirm it contains:

```json
"mcpServers": {
  "redherring": {
    "command": "/Users/amandangar/.local/bin/uv",
    "args": ["--directory", "/Users/amandangar/Desktop/redheering/redherring", "run", "redherring"]
  }
}
```

## 3. Restart Claude Desktop

Quit it completely (⌘Q, not just close the window), then reopen it.

**Check A, the tools load:** open a new chat → click the tools/connectors icon below the message box. You should see **redherring** with 8 tools: `find_company`, `scan_prospectus`, `extract_promises`, `check_promises`, `tone_drift`, `say_vs_do`, `trace_ipo_money`, `company_report_card`.

If it's missing: Settings → Developer → look at the redherring entry for an error, and open the log (`~/Library/Logs/Claude/mcp-server-redherring.log`). Send me the last 30 lines.

## 4. Check the visual report card

In a new chat type:

> Give me a RedHerring report card for Ola Electric.

Claude should call `company_report_card`. **Check B, the card renders** as an interactive panel (not just text) showing:

- [ ] Company name, "NSE: OLAELEC · listed 2024-08-09", and a "Data as of:" line
- [ ] On the hosted connector: "Live NSE data blocked from this server; using the bundled snapshot dated …"
- [ ] Four verdict tiles: guidance **Unreliable** (met 7 of 11; misses 28% short on average), IPO money **Mostly changed** (₹1,898 cr, 36%, incl. the ₹1,228 cr battery cell plant budget), insiders **Some concerns** (₹260 cr loan repayment quoted), prospectus **Moderate**
- [ ] "What this means" and "What to check next" boxes side by side
- [ ] Expandable sections: Findings, Promises by quarter, Where the IPO money went (short labels; full legal name on hover), Tone, Scores and sources
- [ ] Not-investment-advice footer

Then try a company outside the demo set: *"Give me a report card on Swiggy."* The first time, it may say it's working in the background (with steps done); ask again after a minute. Expect guidance **Not enough history**, IPO money **As promised**, insiders **Not applicable** (no promoter), prospectus **Low**.

If only text appears (no panel): the tool still works; the host didn't render the MCP App. Note which Claude Desktop version you have (Claude → About) and screenshot the reply. The card's handshake protocol version is our best reading of the MCP Apps spec, so this is the main thing to confirm.

Try dark mode too (System Settings → Appearance → Dark): the card should switch colours.

## 5. Spot-check numbers against the fact-check

Ask in the same chat:

1. "Scan Hyundai Motor India's prospectus." → expect 100% offer for sale, promoter 100% → 82.5%, and litigation **₹6,243.1 cr** with **1,199 cases** in the evidence.
2. "Where did Ola Electric's IPO money go?" → expect as of **2026-09-30**, ₹5,138.6 cr of ₹5,275.1 cr used (97%), a "use of IPO money was changed after listing" note naming the moves (₹850.6 cr from the cell-plant capex to organic growth, ₹300 cr to the new debt-repayment object, ₹77 cr to general corporate purposes) and the approval ("AGM notice held on 22nd August 2025 and postal ballot … April 22, 2026").
3. "Did DOMS keep its promises?" → expect 6 kept, 0 missed (guidance verdict Reliable), and each unverified promise saying which sources were checked.
4. "Check say vs do for Ola Electric." → the Oct 2026 pledge finding is LOW "explained by filing" and quotes "solely to fund his subscription to the issue"; the Dec 2025 quarter is MEDIUM "shares sold, reason stated" (2.19 pp; quotes the ₹260 crore loan repayment and lists the three bulk deals); the Jun and Nov 2026 stake falls are LOW "dilution, not selling".

## 6. Report back

Copy this and fill it in:

```
Claude Desktop version:
A. Tools load (8 tools listed):            yes / no
B. Card renders as a panel:                yes / no / text only
   As-of date shows 2026-09-30:            yes / no
   Dark mode works:                        yes / no
Spot checks 1–4 match:                     1 _ 2 _ 3 _ 4 _
Data-as-of line shows:                     yes / no
Anything odd (paste text or screenshot):
```

## 7. Remote (the hosted instance)

Deployed Nov 29 at `https://redherring.onrender.com` (verified: health OK, 8 tools listed, report cards for all 4 demo companies match the local run).

1. Open `https://redherring.onrender.com/health`; expect `{"status": "ok", ...}` (the first request may take ~30–60 s while the free instance wakes).
2. Claude → Settings → Connectors → **Add custom connector** → URL `https://redherring.onrender.com/mcp`.
3. Repeat steps 4–5 in a new chat. Expect notes saying "using bundled snapshot from <date>": NSE blocks cloud servers, so the hosted demo uses the committed snapshot for NSE data. Prospectus data still comes live from SEBI.
