---
description: Technical analysis of a stock (NSE, BSE or US) with score, levels, patterns and a trade plan
argument-hint: <stock> [swing|positional|long-term] [capital e.g. 10L or 500000] [risk% e.g. 1%] [backtest] [report]
allowed-tools: mcp__technical-analysis__resolve_symbol, mcp__technical-analysis__analyze_stock, mcp__technical-analysis__get_quote, mcp__technical-analysis__open_chart, mcp__technical-analysis__backtest_setup, mcp__technical-analysis__export_report, mcp__technical-analysis__get_levels, mcp__technical-analysis__get_patterns
---

Run a technical analysis for: **$ARGUMENTS**

Use only the `technical-analysis` MCP tools. Every number must come from their results; never invent values.

1. **Parse the arguments.**
   - The first word(s) are the stock: a name, ticker or BSE code, e.g. `reliance`, `TCS`, `500325`, `AAPL`, `nifty`.
   - Horizon (optional): `swing`, `positional` or `long-term`.
   - Capital (optional): `10L` = 1000000, `1cr` = 10000000, `5k` = 5000, or a plain number.
   - Risk (optional): `1%` = risk_pct 1, allowed range 0.25–2.
   - Flags (optional): `backtest`, `report`.

   If no stock is given, ask for one and stop.
2. Call `resolve_symbol` with the stock text. If it fails, say so and suggest the exact ticker format (`RELIANCE.NS`, `RELIANCE.BO`, `AAPL`).
3. Call `analyze_stock` with the resolved symbol and any horizon, capital or risk you parsed. Capitalise the horizon as `Swing`, `Positional` or `Long-term`.
4. Call `open_chart` for the workspace link.
5. Reply in this format and keep it tight:

   ### {name} ({symbol}) · {exchange} · {price} ({% change vs prev_close})
   **Verdict:** {verdict} · score {total}/100 · {confidence} confidence, followed by one line on the main confidence reason.

   **Why:** the 3 `top_evidence` items as bullets.

   **Score breakdown:** a table of the 7 components with columns Component, Weight, Sub-score, Contribution, and a short reason from each component's `explain`.

   **Levels:** the top 3 resistance zones (nearest first) and the top 3 support zones, each with its range, distance in %, and the first 2–3 contributing tools.

   **Patterns & signals:** active patterns (name, status, breakout, target, invalidation), plus recent candle signals and divergences. Write "none active" if empty.

   **Plan ({horizon}):**
   - If the status is `trade`: the T1/T2/T3 zones with quantities and conditions, the stop, the R:R, position size and ₹ at risk, Target 1, Target 2, the runner rule, and the time and thesis stops.
   - If the status is `no trade`: the reasons, and the level that would change the view.

   **Scenarios:** bull, base and bear, each in one line with its trigger level and targets. Give probabilities if present, otherwise suggest adding `backtest`.

   **Context:** one line each for the regime label, RS vs benchmark (RRG quadrant, universe quintile), India data (delivery % trend, OI quadrant, PCR, price band) when present, and the next results date.

   **Data:** the price source and as-of time, any unavailable inputs, and whether prices are delayed. Then the chart link (it needs `make dev` running).

6. If the arguments include `backtest`, also call `backtest_setup` and add a section with CAGR vs buy-and-hold, max drawdown, win rate, expectancy (R), trade count, walk-forward in-sample vs out-of-sample expectancy, and any overfitting warning.
7. If the arguments include `report`, also call `export_report` (docx) and give the file path.
8. Mention the live, auto-updating dashboard, **Live Technicals**: https://claude.ai/artifact/T92h6GU9mHaPcnLTYR8Gac. Typing the same stock there refreshes the chart, score, levels and plan every 30 s, in the Claude desktop app with the server installed (`make claude-desktop`).

End with: "Analysis only, not investment advice."
