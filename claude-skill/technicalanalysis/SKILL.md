---
name: technicalanalysis
description: Technical analysis of an NSE, BSE or US stock with a live, auto-updating web page. Use when the user writes "/technicalanalysis <stock>", "technicalanalysis <stock>", "technicals <stock>" or "/technicals <stock>" (e.g. "/technicalanalysis reliance", "technicalanalysis TCS positional 10L 1%"), or asks for technicals, levels, a trade plan or the verdict on a stock.
---

# technicalanalysis

The analysis runs on a hosted service: https://technical-analyst.vercel.app (Markets home with all 752 Nifty Total Market stocks by sector; Ctrl/⌘K searches any stock).

If no stock is given, reply with the Markets home link https://technical-analyst.vercel.app and ask which stock to analyse.

## Steps

1. **Take the stock** from the message: a name, ticker or BSE code (`reliance`, `TCS`, `500325`, `AAPL`, `nifty`). Optional extras:
   - horizon: `swing`, `positional` or `long-term`;
   - capital: `10L` = 1000000, `1cr` = 10000000;
   - risk: `1%` → `risk_pct=1`.
2. **Fetch the analysis** (plain text; a first request can take up to about 30 s):
   `https://technical-analyst.vercel.app/?api=brief&symbol=<STOCK>` and append `&horizon=Positional`, `&capital=1000000` and `&risk_pct=1` only when given. URL-encode the stock (`^NSEI` → `%5ENSEI`).
3. **Reply** using only numbers from that text:
   - **Header:** `### {name} ({symbol}) · {price} ({change}%)`.
   - **Verdict:** verdict, score /100, confidence and its reason.
   - **Why:** the evidence items as bullets.
   - **Score breakdown:** a table of the components (weight, sub-score, points, reason).
   - **Levels:** resistance and support zones with distance % and tools.
   - **Patterns:** each pattern with breakout, target and invalidation.
   - **Plan:** if a trade, the entries, stop and targets; if no trade, the reasons and the trigger level.
   - **Scenarios:** bull, base and bear, each with its trigger and targets.
   - **Context:** regime, RS, F&O, delivery and next results.
   - **Sources:** the data sources and timestamps.
4. **Always end with the live link** `https://technical-analyst.vercel.app/?s=<STOCK>`. That page shows the chart with levels and plan lines, the verdict, plan, score breakdown, level ladder, scenarios, patterns and context, with sources and IST timestamps, and refreshes every 30 s.
5. If the fetch fails or times out, say so briefly and still give the live link.

End with: "Analysis only, not investment advice."
