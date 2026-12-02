# Technical Analysis Agent — Build Specification

This file is the full specification for the project in this repository (`Technical-Analysis`). It is built by Claude Code **cloud sessions** (claude.ai/code) across several sessions. `CLAUDE.md` holds the standing rules; `PLAN.md` tracks progress between sessions.

---

## 0. Operating rules for Claude Code (cloud sessions)

1. **Work autonomously.** Do not stop to ask questions. Where a decision is open, pick the option you would recommend, log it in `DECISIONS.md` (decision, alternatives, reason), and continue.
2. **Session continuity.** A cloud session can pause or expire, and later sessions start fresh. Therefore:
   - On first run, create `PLAN.md` from the milestones in Section 10. Each milestone gets a checkbox, a status line and a "Next step" line.
   - At the start of every session, read `CLAUDE.md`, this spec, `PLAN.md` and `DECISIONS.md`, then resume at the first unchecked milestone.
   - Commit after every meaningful step, and push to the session branch after every milestone. Before the session ends or context gets long, update `PLAN.md` with exactly what is done and what is next, then commit and push.
   - Aim for 2–4 milestones per session. At the end of each session, open (or update) a pull request to `main` whose description summarises the milestones completed, test results and open issues.
3. **Verify as you go.** After each milestone, run the relevant tests and fix failures before moving on. No stubs, TODOs or mocked data in application code. Mocks and recorded fixtures are allowed only under `tests/`.
4. **Data honesty.** Every number shown in the UI must come from market data or a computation over it, and must carry its source and timestamp.
5. **Analysis only.** The app must never place, modify or cancel orders, even if a broker API allows it.
6. **Cloud sandbox constraints.**
   - The VM runs Ubuntu 24.04 with Python 3, uv, pip, pytest and ruff, Node 22 (npm, pnpm), and Chrome for Testing at `$CHROME_PATH`. Use `$CHROME_PATH` for Playwright (`executablePath`) rather than downloading browsers.
   - Outbound network is allowlisted. If a data host is blocked, do not work around it. Use recorded fixtures for tests, note the blocked host in `PLAN.md` under "Environment issues", and continue.
   - Foreground commands time out after about 2–10 minutes. Run dev servers and long jobs in the background, and keep the test suite fast (under 3 minutes).
   - `.claude/settings.json` runs `scripts/session_start.sh` on session start to install dependencies. Keep that script idempotent and fast, and update it whenever you add a dependency file.
   - The person reviewing cannot open ports on this VM, so prove the UI works with Playwright screenshots saved to `docs/screenshots/` and committed.
7. **Secrets.** Never commit keys. Every key is read from environment variables, and `.env.example` documents each one.
8. **Runnable outside the cloud.** The finished repo must run in two ways: (a) locally with `make setup && make dev`, and (b) in **GitHub Codespaces** via `.devcontainer/devcontainer.json`, which forwards ports 8000 (API) and 5173 (UI), runs `make setup` on create, and installs Python 3.11+ and Node 22. Every OAuth redirect URL (Upstox) must be configurable through `.env`, because Codespaces URLs differ from localhost.

---

## 1. What to build

A local web app plus an MCP server that, for any stock I type (NSE, BSE or US), will:

- pull real-time and historical market data from free sources;
- render **live, interactive, TradingView-style charts** that I can pan, zoom, switch timeframe on, and draw on;
- run a **complete technical analysis**: trend, support/resistance, chart patterns, candlesticks, indicators, Fibonacci, volume, relative strength, market regime, sentiment;
- produce a **composite score and verdict** with confidence;
- generate a **forward-looking investment plan**: staggered entries, stop, position size, staggered profit booking, trailing exit, time stop, and bull/base/bear scenarios with trigger levels;
- **backtest** the plan's setup on that stock's history net of Indian costs;
- update the analysis as new ticks and candles arrive, so it is a live workspace and not a one-off snapshot.

The methodology is specified in Sections 4–6. Implement it exactly. Where it leaves room, use the CFA/CMT-standard definitions.

---

## 2. Tech stack (decided; record any deviation in DECISIONS.md)

| Layer | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn, pandas, numpy, scipy, pydantic v2 |
| Indicators | Implement in-house (numpy/pandas) so the formulas match Section 5 exactly. Cross-check against the `ta` library in tests (tolerance 1e-6 after warm-up). No TA-Lib C dependency. |
| Storage / cache | DuckDB (or SQLite) for candles and analysis snapshots; parquet cache per symbol/interval |
| Live transport | FastAPI WebSocket `/ws/stream/{symbol}` pushing ticks, candle updates and re-computed signals |
| Scheduler | APScheduler for polling fallbacks and end-of-day refreshes |
| Frontend | React 18 + Vite + TypeScript + Tailwind; TradingView **Lightweight Charts v5** (Apache-2.0) with multiple panes; keep the TradingView `attributionLogo` enabled (licence requirement) |
| Drawing tools | Lightweight Charts plugins (custom primitives) for: trendline, horizontal ray, Fibonacci retracement/extension, rectangle zone, measured-move projection. Drawings persist per symbol in local storage and the DB. |
| State | Zustand or TanStack Query |
| MCP server | Python `mcp` SDK (FastMCP), stdio transport |
| Reports | Export analysis to **Word (.docx via python-docx)** and HTML. Corporate style: blue, white and black. |
| Tests | pytest (backend), Vitest (frontend), Playwright smoke test (chart loads, analysis panel renders) |
| Packaging | `Makefile` + `.env.example`; optional `docker-compose.yml` |

---

## 3. Data layer (free sources, provider abstraction)

Create `DataProvider` with methods `search(query)`, `history(symbol, interval, start, end)`, `quote(symbol)`, `stream(symbols)` (async generator), and `meta(symbol)`. Implement the providers below and a **router** that picks the best available one per request and falls back automatically, logging which source served each response.

| Priority | Provider | Use for | Notes |
|---|---|---|---|
| 1 (India live) | **Upstox Developer API** | NSE/BSE real-time ticks via Market Data Feed **V3** WebSocket (protobuf), historical and intraday candles | Free per Upstox. Needs `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, OAuth redirect flow; build a one-click local login page that stores the daily access token. Map symbols through Upstox's instrument master (download and cache it daily). V2 feed is discontinued, so use V3 only. |
| 2 (India live, paid optional) | **Zerodha Kite Connect** | Live ticks + history if I add a paid Connect key (₹500/month) | The free Personal tier has no market data. Disable this provider if no Connect key is set. |
| 3 (default history + global) | **yfinance** | Daily/weekly/monthly history (adjusted and unadjusted), intraday (≤60 days for 5m–60m), US stocks, indices, fallback quotes | No key. Symbols: `RELIANCE.NS`, `RELIANCE.BO`, `^NSEI`, `^BSESN`, `^NSEBANK`, `^INDIAVIX`, `USDINR=X`, `BZ=F`. Unofficial, so add retry with backoff, a request throttle, and a cache. When no live feed is configured, poll every 15 s during market hours and label data "delayed". |
| 4 | **Alpha Vantage** | Fallback history, news sentiment (`NEWS_SENTIMENT`) | Free key = 25 requests/day and 5/min. Enforce a daily budget counter and never spend it on data yfinance can serve. |
| 5 | **Twelve Data** | US/FX real-time fallback | Free = 8 credits/min, 800/day; free plan does not cover NSE. |
| India extras | **NSE public data** (via `jugaad-data` / `nsepython` or direct with polite headers) | Delivery %, FII/DII flows, option chain (PCR, max OI strikes), F&O OI, price band, bhavcopy | Fragile: wrap in try/except, cache aggressively, degrade gracefully, and show "unavailable" rather than failing. |

Requirements:
- **Symbol resolver:** typing "reliance", "RELIANCE", "500325" or "AAPL" resolves to a canonical instrument with exchange, currency, sector, benchmark index (Nifty 50 for NSE large caps, the relevant sector index when known, S&P 500 for US) and price-band info.
- **Intervals:** 1m, 5m, 15m, 30m, 1h, 1d, 1wk, 1mo. Resample from the finest available data where a provider lacks an interval.
- **Corporate actions:** use adjusted series for indicators and backtests; show unadjusted prices on the chart when I toggle "as traded".
- **Market calendar:** NSE/BSE trading hours 09:15–15:30 IST and holidays (`pandas_market_calendars` XNSE, or a maintained holiday list), plus NYSE for US. All timestamps are stored in UTC and displayed in the exchange timezone.
- **Live candle builder:** aggregate ticks into the current candle for every subscribed interval and push updates over the WebSocket. Re-run the incremental analysis on each candle close, and the light-weight parts (levels distance, plan status) on each tick.
- Put secrets in `.env` only, add `.env.example`, and never log keys.
- **Tests never depend on the live network.** Record real provider responses once (vcrpy / pytest-recording) into `tests/fixtures/` and replay them in CI and cloud sessions. Mark live-network tests `@pytest.mark.live` and skip them by default (`make test-live` runs them).
- Respect Alpha Vantage's free budget (25/day): never call it from tests or the session-start script.

---

## 4. Analysis engine — modules (Python package `engine/`)

Each module returns typed pydantic results plus the chart overlays it wants drawn (lines, zones, markers, labels) in a common `Overlay` schema, so the frontend renders everything generically.

1. **`structure`** — ATR-ZigZag swing detection (reversal threshold k×ATR(14), default k = 2.5 daily, 2 weekly) and fractal pivots (N = 3). Classifies trend per timeframe as uptrend (HH/HL), downtrend (LH/LL) or range. Reports the last swing high/low and the dominant swing used for Fibonacci.
2. **`levels`** — candidate levels from: swing pivots (touch count, recency, volume at price), volume profile (high- and low-volume nodes over 6 and 12 months), 20/50/100/200 SMA and 20/50 EMA, anchored VWAPs (from the 52-week high, 52-week low, last earnings date and major pivots), classic pivots (P, R1–R3, S1–S3), gap edges, round numbers, 52-week high/low, all-time high, Fibonacci levels, and pattern targets. **Cluster** levels within 0.5×ATR(14); score each cluster by the weighted count of contributing tools (weekly > daily; more touches > fewer). Output the top 3 support and top 3 resistance zones with their contributing tools listed.
3. **`trendlines`** — automatic trendlines through swing points (best fit with at least 3 touches, least violation), regression channel (±2σ), and break detection.
4. **`patterns`** — rule-based detectors with explicit geometric tolerances for: head & shoulders (top/inverse, including complex), double/triple top/bottom, rounding bottom, cup with handle (O'Neil rules: cup 7–65 weeks, depth 12–33%, handle in the upper half on light volume), ascending/descending/symmetrical triangles, rectangles, flags, pennants, rising/falling wedges, bump-and-run, island reversal and broadening patterns. For each: status (forming / confirmed / failed / target hit), breakout level, volume confirmation (≥1.5× 50-day average), measured target, invalidation level, and Bulkowski reliability info (performance rank and failure rank) from a static table in `engine/data/bulkowski.json`. Failure is defined as price not moving more than 5% beyond the breakout before reversing.
5. **`candles`** — hammer, inverted hammer, shooting star, hanging man, doji types, engulfing, piercing / dark cloud, morning/evening star, harami, three soldiers/crows, marubozu, tweezer. Report a candle signal only when it sits within 0.5×ATR of a level zone, and flag whether the next bar confirmed it.
6. **`indicators`** — trend: SMA/EMA, MACD (12,26,9), ADX/DMI (14), Parabolic SAR (0.02/0.2), Ichimoku (9,26,52), Supertrend (10,3), Aroon (25). Momentum: RSI (14, Wilder), Stochastic (14,3,3), Stoch RSI, ROC (12 and 12-1 month), CCI (20), Williams %R (14). Volatility: ATR (14), Bollinger (20,2) with %B and BandWidth, Keltner (20,2×ATR), Donchian (20/55), historical volatility (20/60). Volume: OBV, A/D, CMF (20), MFI (14), VWAP, volume vs 50-day average. Every parameter is user-editable from the UI.
7. **`divergence`** — regular and hidden divergences between price swings and RSI, MACD histogram and OBV.
8. **`fibonacci`** — auto retracement (23.6, 38.2, 50, 61.8, 78.6) and extension (127.2, 161.8, 200, 261.8) from the dominant swing; AB=CD projections; mark confluence with other levels.
9. **`elliott`** (optional, scenario-only) — propose up to two wave counts that obey the hard rules (wave 2 < 100% of wave 1; wave 3 not shortest; wave 4 no overlap with wave 1). Show each with its invalidation level. It contributes **zero** weight to the score.
10. **`relative_strength`** — ratio vs benchmark and vs sector index over 3/6/12 months, Mansfield RS, RS-line new high/low, and RRG quadrant (RS-Ratio vs RS-Momentum).
11. **`regime`** — benchmark vs 200-day MA, India VIX level and percentile, breadth (% of Nifty 50 or Nifty 500 constituents above their 50/200-day MA, computed from cached constituent data refreshed daily), FII/DII 5-day and 20-day net flows, USD/INR and Brent trend.
12. **`india`** — delivery % trend (20-day), price-band category and circuit proximity, and for F&O stocks: OI/price quadrant (long build-up / short build-up / short covering / long unwinding), PCR and the highest call/put OI strikes.
13. **`seasonality`** — month-of-year average returns and hit rates for the stock (10+ years where available), plus days around results dates.
14. **`news`** (optional) — Alpha Vantage news sentiment as context only, zero score weight.

---

## 5. Scoring and verdict (`engine/score.py`)

Each component is scored −1…+1, multiplied by its weight, and summed to a total of −100…+100. Weights live in `config/scoring.yaml` and are editable in a settings drawer.

| Component | Weight | +1 | −1 |
|---|---|---|---|
| Primary trend (weekly) | 25 | HH/HL above rising 40-week MA | LH/LL below falling 40-week MA |
| Intermediate trend (daily) | 20 | Price > 20 > 50 > 200 MA, ADX > 25 with +DI > −DI | Inverse stack, ADX > 25 with −DI > +DI |
| Momentum | 15 | RSI holding 40–80, MACD > 0 and rising, positive 12-1 ROC | RSI holding 20–60, MACD < 0 and falling, negative 12-1 ROC |
| Relative strength | 15 | RS line at new high, top quintile | RS line at new low, bottom quintile |
| Volume / accumulation | 10 | OBV confirming, CMF > 0.1, rising delivery % | OBV diverging lower, CMF < −0.1 |
| Pattern & level | 10 | Confirmed bullish breakout / at strong support | Confirmed bearish breakdown / at strong resistance |
| Market regime | 5 | Index above rising 200-day MA, breadth > 60% | Index below falling 200-day MA, breadth < 30% |

Use graded, not binary, sub-scores (for example linear interpolation between thresholds). Verdict bands: ≥ +60 strong bullish; +20…+59 bullish; −19…+19 neutral/range; −59…−20 bearish; ≤ −60 strong bearish.

**Confidence** (High / Medium / Low) is separate from direction. It is High when the weekly and daily agree and at least 3 component families align. It drops a grade for each of: ADX < 20, timeframes conflicting, results or a major event inside the holding window, or data degraded or delayed.

Show the full score breakdown (each component's raw inputs, sub-score and contribution) in the UI. **No black boxes.**

---

## 6. Investment plan generator (`engine/plan.py`)

Inputs: the analysis, my capital (default ₹10,00,000, editable), risk per trade r (default 1%, range 0.25–2%), horizon (Swing / Positional / Long-term; infer a default from the score's timeframe alignment), and max portfolio heat (default 6%).

Outputs:

1. **Bias & thesis** — direction, verdict, confidence, and the three strongest pieces of evidence in one line each.
2. **Invalidation / stop** — the wider of: structural (beyond the nearest strong support zone + 0.25–0.5×ATR) and volatility (2–3×ATR(14) by horizon). Reject the plan as "no trade" if reward-to-risk to the first resistance zone is < 2R, and say why.
3. **Position size** — shares = (capital × r) / (entry − stop), rounded down to whole shares. Also show the ₹ at risk, % of capital deployed, and a gap-risk size that assumes a gap through the stop equal to the stock's 95th-percentile overnight gap.
4. **Staggered entries**
   - T1 = 40% on the confirmation trigger (close beyond the breakout level on ≥1.5× volume, or a confirmed reversal candle at a strong support zone with score ≥ +20).
   - T2 = 30% on a pullback or throwback to the breakout level / first support zone or the 38.2–50% retracement of the first leg, which must hold as a higher low.
   - T3 = 30% on a close above the post-entry swing high with score still ≥ +20.
   - For each: price zone, condition, quantity and the order type to use (limit / stop-limit / GTT).
   - Never average down below the stop.
5. **Staggered exits**
   - Target 1 = 30–33% at the first resistance zone or 1.5–2R, then move the stop to breakeven.
   - Target 2 = 30–33% at the pattern measured target or Fib 161.8%, whichever sits nearer a resistance zone.
   - Runner = trailed by a Chandelier exit (highest high − 3×ATR(22)) for Positional, the 20-day low or Supertrend for Swing, and a weekly close below the 40-week MA for Long-term.
   - Plus a **time stop** (no 1R progress within the expected holding period) and a **thesis stop** (score < 0 or a confirmed bearish pattern).
6. **Scenarios (forward-looking)** — Bull / Base / Bear, each with its trigger level, path, target zones and what to do with each tranche. Probabilities come from the backtest hit rate of the same setup on this stock (and on sector peers if the sample is under 30), with the sample size shown. Expected ranges come from ATR and historical volatility (1σ ≈ price × σ_daily × √n) for 5, 20 and 60 sessions, drawn as a cone on the chart.
7. **Calendar** — next results date (if available), F&O expiry, index rebalancing and known events inside the horizon.
8. **Live plan tracker** — once I mark tranches as "taken" (manually, in the UI), track each one's P&L, the distance to stop and targets, and which rule fires next. Raise in-app alerts (and optional desktop notifications) when price enters an entry zone, hits a target or stop, or when the score crosses a band.

---

## 7. Backtesting (`engine/backtest.py`)

- Event-driven backtester that replays the **exact plan logic** (staggered entries, stops, partial exits, trailing, time stop) bar by bar with no look-ahead. Signals are computed only on data up to the bar's close and filled on the next bar's open.
- **Indian cost model** for delivery equity: brokerage (configurable, default ₹0), STT 0.1% on buy and sell, exchange transaction charges, SEBI fee, stamp duty 0.015% on buy, GST 18% on brokerage + exchange charges, and slippage (default 0.05%, editable). Make every rate a config value with a comment, and verify the current rates against NSE/broker calculators at build time (note the check in DECISIONS.md).
- Walk-forward validation: optimise only on in-sample windows, report out-of-sample separately, and show both side by side.
- Metrics: CAGR, total return vs buy-and-hold, max drawdown, Sharpe, Sortino, win rate, average win/loss, expectancy (R), profit factor, exposure, number of trades, and average holding period.
- Charts: equity curve vs buy-and-hold, drawdown, trade markers on the price chart, and R-multiple distribution.
- Guard against overfitting: show a warning when the number of parameter combinations tested is large relative to the number of trades.

---

## 8. Frontend (the workspace)

Layout (desktop first, responsive). Blue/white/black corporate palette with a dark-mode toggle.

- **Top bar:** symbol search with autocomplete, exchange badge, live price, change, a "Live / Delayed / Closed" status dot, data source label, and last-update time.
- **Main chart (Lightweight Charts v5):**
  - candles / bars / line / Heikin-Ashi; log/linear toggle; interval switcher (1m … 1mo); multi-timeframe sync;
  - overlays toggled from a left panel: MAs, Bollinger, Keltner, Ichimoku, Supertrend, VWAP/anchored VWAPs, auto Fibonacci, support/resistance zones (shaded, labelled with their tool count), trendlines and channels, detected patterns (outlined with neckline, breakout, target and invalidation), candle signals (markers), divergence lines, volume profile on the right axis, plan levels (entries, stop, T1/T2 as dashed lines), and the scenario cone;
  - drawing tools I can add, move and delete; drawings persist;
  - crosshair tooltip with OHLCV and indicator values; click a pattern or zone to see why it was detected.
- **Indicator panes:** volume, RSI, MACD, ADX/DMI, Stochastic, OBV, RS-vs-benchmark; add, remove and reorder; parameters editable inline.
- **Right panel tabs:**
  1. *Verdict* — score gauge, verdict, confidence, score breakdown table, top evidence.
  2. *Levels* — support/resistance zones with contributing tools, distance in % and ATRs.
  3. *Patterns & Signals* — active patterns with Bulkowski ranks, candle signals, divergences, crossovers, with timestamps.
  4. *Plan* — the full investment plan from Section 6 with editable capital, risk and horizon; recalculates instantly.
  5. *Scenarios* — bull/base/bear cards with probabilities, sample sizes and trigger levels.
  6. *Backtest* — run, results, equity curve.
  7. *Context* — market regime, sector RRG, India data (delivery %, FII/DII, OI quadrant, PCR, price band), seasonality heatmap, news sentiment.
- **Watchlist** with live mini-sparklines and score badges; a **multi-chart** grid (2 or 4 charts).
- **Export:** "Download report" to `.docx` (cover, verdict, annotated chart snapshot PNG, levels, patterns, plan, scenarios, backtest, data sources with timestamps) and to HTML.
- Every panel shows the data source and as-of time. Degraded data shows a visible amber banner.

---

## 9. MCP server (`mcp_server/`)

Expose the engine so Claude (Claude Code, Claude Desktop) can use it conversationally:

| Tool | Description |
|---|---|
| `resolve_symbol(query)` | Canonical instrument |
| `get_quote(symbol)` | Live/latest quote with source and timestamp |
| `get_history(symbol, interval, period)` | OHLCV |
| `analyze_stock(symbol, horizon?, capital?, risk_pct?)` | Full analysis + score + plan (JSON) |
| `get_levels(symbol)` | Support/resistance zones |
| `get_patterns(symbol)` | Active patterns and signals |
| `backtest_setup(symbol, years?)` | Backtest summary |
| `open_chart(symbol)` | Returns the local URL of the chart workspace for that symbol |
| `export_report(symbol, format='docx')` | Path to the generated report |

Register it for this project in `.mcp.json`, and also add the external MCPs as optional entries (yfinance MCP, Zerodha Kite MCP at `https://mcp.kite.trade/mcp`, Alpha Vantage MCP). Document `claude mcp add` commands in the README.

---

## 10. Milestones (copy into PLAN.md; each session resumes at the first unchecked one)

| # | Milestone | Suggested session |
|---|---|---|
| 1 | Scaffold: repo layout (`backend/`, `frontend/`, `engine/`, `mcp_server/`, `tests/`), Makefile (`setup`, `dev`, `test`, `test-live`, `lint`), `.env.example`, config files, `.devcontainer/`, GitHub Actions CI running lint + tests on PRs, update `scripts/session_start.sh` | 1 |
| 2 | Data layer: yfinance provider, cache, symbol resolver, market calendar, recorded fixtures for RELIANCE.NS, TCS.NS, HDFCBANK.NS, ^NSEI, ^INDIAVIX and AAPL | 1 |
| 3 | Indicators + tests cross-checked against `ta` | 1 |
| 4 | Structure, levels and clustering, trendlines, Fibonacci, candles, divergence | 2 |
| 5 | Patterns + `bulkowski.json` + tests on synthetic and recorded examples | 2 |
| 6 | Relative strength, regime, India extras (with fixtures), seasonality | 2 |
| 7 | Scoring + plan generator + property tests (risk never exceeds r; stop beyond entry; tranches sum to 100%) | 3 |
| 8 | Backtester + Indian cost model + walk-forward | 3 |
| 9 | FastAPI REST + WebSocket streaming + live candle builder; Upstox V3 provider with OAuth login page; Kite provider (optional); Alpha Vantage / Twelve Data fallbacks with budgets | 4 |
| 10 | Frontend workspace (Section 8): chart, overlays, panes, drawing tools, tabs | 4–5 |
| 11 | MCP server + `.mcp.json` | 5 |
| 12 | DOCX/HTML report export | 5 |
| 13 | End-to-end: run against recorded data for RELIANCE.NS, INFY.NS, a price-band small cap, ^NSEI and AAPL; Playwright screenshots of each workspace into `docs/screenshots/`; fix rendering issues | 6 |
| 14 | `README.md` (local + Codespaces setup in under 10 steps, API key guide), `docs/METHODOLOGY.md` (Sections 4–7 with formulas), final `DECISIONS.md` review | 6 |

## 11. Acceptance criteria

- CI passes on every PR, and all non-live tests pass in a cloud session.
- In Codespaces or locally, `make dev` serves the workspace on port 5173. Typing a symbol shows a chart within 3 s from cache (10 s cold).
- With an Upstox token set, NSE prices update tick-by-tick during market hours. Without it, they update by polling every 15 s and are labelled "Delayed".
- Changing interval, toggling overlays, editing indicator parameters, and editing capital/risk/horizon all update the chart and plan without a page reload.
- Every analysis output traces to its inputs (click-through explanation), and every number has a source and timestamp.
- The plan always contains: stop, size, 3 entry tranches, 2 targets + trail, time stop, thesis stop, 3 scenarios with trigger levels — or a clear "no trade" with the reason.
- The backtest runs in under 20 s for 10 years of daily data.
- No browser console errors in the Playwright end-to-end run, and screenshots are committed.
