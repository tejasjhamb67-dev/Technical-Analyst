---
name: technicals
description: Technical analysis of an NSE, BSE or US stock with a live, auto-updating dashboard. Use when the user types "/technicals <stock>" or asks for technicals, a chart read, levels, a trade plan or the verdict on a stock (e.g. "technicals reliance", "/technicals TCS positional 10L 1%").
---

# /technicals

Uses the **technical-analysis** MCP server, which runs on the user's computer and is registered in the Claude desktop app with `make claude-desktop`. Use only its tools; every number must come from their results.

## Steps

1. **Parse the request.**
   - Stock: a name, ticker or BSE code (`reliance`, `TCS`, `500325`, `AAPL`, `nifty`).
   - Optional horizon: `swing`, `positional`, `long-term`.
   - Optional capital: `10L` = 1000000, `1cr` = 10000000, or a number.
   - Optional risk: `1%` → risk_pct 1, range 0.25–2.
   - Optional flags: `backtest`, `report`.
2. **Resolve:** call `resolve_symbol`. If it fails, suggest exact tickers (`RELIANCE.NS`, `RELIANCE.BO`, `AAPL`).
3. **Analyse:** call `analyze_stock` with the symbol and any horizon, capital or risk. Capitalise the horizon as `Swing`, `Positional` or `Long-term`.
4. **Reply tightly:**
   - **Header:** `### {name} ({symbol}) · {exchange} · {price} ({change_pct}%)`
   - **Verdict:** verdict, score /100, confidence, and the main confidence reason in one line.
   - **Why:** the 3 `top_evidence` bullets.
   - **Score breakdown:** a table of the 7 components (weight, sub-score, contribution, short reason).
   - **Levels:** the top 3 resistance and top 3 support zones, each with range, distance % and 2–3 tools.
   - **Patterns & signals:** active patterns (status, breakout, target, invalidation), recent candles and divergences.
   - **Plan:** if `trade`: T1/T2/T3 zones with quantities and conditions, stop, R:R, size and ₹ at risk, targets, runner, time and thesis stops. If `no trade`: the reasons and the level that would change the view.
   - **Scenarios:** bull, base and bear, each with its trigger and targets. Probabilities only if present; otherwise suggest `backtest`.
   - **Context:** regime, RS (RRG quadrant, quintile), India data (delivery trend, OI quadrant, PCR, price band), next results date.
   - **Data:** price source, as-of time, delayed or not, unavailable inputs.
5. **Live dashboard:** end with a link to **Live Technicals**, https://claude.ai/artifact/T92h6GU9mHaPcnLTYR8Gac. Tell the user to type the same stock there: the chart, score, levels and plan refresh every 30 s from the local server. It works in the Claude desktop app.
6. If the request includes `backtest`, also call `backtest_setup` and summarise: CAGR vs buy-and-hold, max drawdown, win rate, expectancy, trades, walk-forward in-sample vs out-of-sample, and any overfitting warning.
7. If the request includes `report`, also call `export_report` and give the file path.

If the technical-analysis tools are not available, say so and point to the setup:
1. Clone the repo.
2. Run `make setup && make claude-desktop`.
3. Restart the Claude desktop app.

End with: "Analysis only, not investment advice."
