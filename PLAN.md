# PLAN.md — build progress

**Status: all 14 milestones complete.** `make test` passes 207 offline tests plus 10 Vitest tests; `make e2e` passes on 5 symbols.

Each session resumes at the first unchecked milestone (SPEC Section 10).

## Milestones

- [x] 1. Scaffold: repo layout, Makefile, `.env.example`, config files, `.devcontainer/`, CI, `scripts/session_start.sh`
  - Status: done. Lint, pytest, vitest and `vite build` pass locally.
  - Next step: —
- [x] 2. Data layer: yfinance provider, cache, symbol resolver, market calendar, recorded fixtures (RELIANCE.NS, TCS.NS, HDFCBANK.NS, ^NSEI, ^INDIAVIX, AAPL)
  - Status: done. yfinance provider (throttle, retry, parquet cache), resolver, XNSE/NYSE calendar, resampling and router. Real fixtures for 17 daily series plus RELIANCE/^NSEI/AAPL intraday are in `tests/fixtures/yf/` (re-record with `python scripts/record_fixtures.py`). 36 tests pass.
  - Next step: —
- [x] 3. Indicators + tests cross-checked against `ta`
  - Status: done. `engine/indicators.py` has every Section 4.6 indicator plus `IndicatorParams`/`compute_all`. Cross-checked against `ta` within 1e-6 on RELIANCE.NS and AAPL; `ta` bugs are documented in DECISIONS. 83 tests pass.
  - Next step: —
- [x] 4. Structure, levels and clustering, trendlines, Fibonacci, candles, divergence
  - Status: done. Modules are `engine/{overlay,structure,levels,trendlines,fibonacci,candles,divergence}.py`, tested on synthetic data and on recorded RELIANCE, TCS, HDFCBANK, ^NSEI, AAPL and SUZLON. 111 tests pass.
  - Next step: —
- [x] 5. Patterns + `bulkowski.json` + tests on synthetic and recorded examples
  - Status: done. `engine/patterns.py` covers H&S (incl. complex/inverse), double/triple tops and bottoms, rounding bottom, cup with handle, triangles, rectangles, wedges, broadening, flags, pennants, bump-and-run and island reversals, with a shared breakout/target/failure lifecycle and overlays. Synthetic tests per pattern plus consistency tests on 5 recorded symbols. 132 tests pass.
  - Next step: —
- [x] 6. Relative strength, regime, India extras (with fixtures), seasonality
  - Status: done. `engine/{relative_strength,regime,india,seasonality}.py` and `backend/data/nse.py` (NSE archive client). Fixtures: 31 days of bhavcopy, 2 F&O bhavcopies, price bands, earnings dates and 3 years of Nifty 50 constituents. 151 tests pass.
  - Next step: —
- [x] 7. Scoring + plan generator + property tests
  - Status: done. `engine/analysis.py` (orchestrator, about 1 s per stock), `engine/score.py` (graded components with full breakdown and confidence), and `engine/plan.py` (entries, stop, sizing, exits, scenarios, cone, calendar, live tracker). Hypothesis property tests cover 300 plans. 165 tests pass.
  - Next step: —
- [x] 8. Backtester + Indian cost model + walk-forward
  - Status: done. `engine/backtest.py`: event-driven replay of the plan (T1/T2/T3, stop, targets, trail, time and thesis stops), Indian cost model, metrics, R distribution, walk-forward with an overfitting warning, and pooled setup stats. 10 years of daily data takes about 1 s. 174 tests pass.
  - Next step: —
- [x] 9. FastAPI REST + WebSocket streaming + live candle builder; Upstox V3 + OAuth; Kite (optional); AV / Twelve Data fallbacks with budgets
  - Status: done. `backend/main.py` (REST: search, resolve, quote, history, indicators, analysis+plan, plan recalculation and tracker, backtest, drawings, news, status; `/auth/upstox`, `/auth/kite`; `/ws/stream/{symbol}`), `backend/services/workspace.py`, `backend/live/{candles,hub}.py`, `backend/store.py` (DuckDB) and the Upstox/Kite/Alpha Vantage/Twelve Data providers with budgets. 198 tests pass.
  - Next step: —
- [x] 10. Frontend workspace (Section 8)
  - Status: done.
    - Top bar: autocomplete search, live/delayed/closed status, intervals, chart types incl. Heikin-Ashi, log/linear, adjusted/as-traded, layout, report links, dark mode.
    - Main chart: every overlay toggle, the volume profile, plan levels and the cone; 7 indicator panes (add/remove/reorder) with inline parameters; 5 drawing tools (persisted); crosshair tooltip; click-through explanations.
    - Seven right-panel tabs (verdict, levels, patterns and signals, editable plan with tracker, scenarios, backtest with equity/drawdown/R chart and walk-forward, context with RRG, India data, seasonality heatmap and news).
    - Watchlist with sparklines and score badges, a 2/4 chart grid with synced crosshair, and WebSocket live updates.
    - Playwright screenshots are in `docs/screenshots/`.
  - Next step: —
- [x] 11. MCP server + `.mcp.json`
  - Status: done. `mcp_server/server.py` (FastMCP, stdio) with all 9 SPEC tools; `.mcp.json` registers it and lists the optional external MCPs. Tests call each tool in-process and do a real stdio handshake.
  - Next step: —
- [x] 12. DOCX/HTML report export
  - Status: done. `backend/report.py` builds a cover, verdict and breakdown, matplotlib chart snapshot, levels, patterns, plan, scenarios, backtest, and sources with timestamps. Served by `/api/report/{symbol}`; the UI has .docx and HTML buttons.
  - Next step: —
- [x] 13. End-to-end on recorded data + Playwright screenshots
  - Status: done. `make e2e` serves the API and UI on recorded data and runs Playwright on RELIANCE.NS, INFY.NS, A2ZINFRA.NS (5% price band), ^NSEI and AAPL: charts render in about 0.5 s with no console errors. Screenshots are in `docs/screenshots/`. Fixed during the run: price bands now use the NSE bhavcopy close, active patterns are limited to recent ones, the time-scale bug from milestone 10 was caught. CI now runs the smoke test too.
  - Next step: —
- [x] 14. README, `docs/METHODOLOGY.md`, final DECISIONS review
  - Status: done.
  - Next step: none; all milestones are complete. Possible follow-ups: verify the Bulkowski figures and cost rates online, Nifty 500 breadth, KiteTicker streaming, and an MCP SDK v2 migration.

## Environment issues

- `www.nseindia.com` (JSON API and homepage) returns Akamai "Access Denied" from the sandbox, so FII/DII flows, the live option chain and the event calendar are unavailable here. The NSE archive host `nsearchives.nseindia.com` works and is used instead where it has the data.

- Yahoo's BSE daily history is broken for `RELIANCE.BO` (it returns 1–3 rows for any range) and `500325.BO` returns nothing. The fixture is kept as a degraded-data case. BSE history should fall back to Upstox (milestone 9) or to the NSE series of the same ISIN.

- The session started on the Default environment, which blocked Yahoo Finance. The session moved to a personal `technical-analysis` environment that allows the SPEC hosts as exact names, because wildcards such as `*.yahoo.com` are not accepted.
- Chrome is at `/usr/bin/google-chrome` (`$CHROME_PATH`). Playwright's own Chromium is at `/opt/pw-browsers/chromium`.

## Web redesign (after milestone 14)
- [x] Institutional UI for the hosted app:
  - Markets home with 25 sector accordions over the Nifty Total Market (752 stocks), with lazy bulk quotes.
  - Ctrl/⌘K command palette.
  - Slim header with an NSE status pill.
  - Rebuilt stock page: section nav, level ladder, scenarios table, full context, sources.
  - Audit: `AUDIT.md`. Screenshots: `docs/screenshots/web_*.png` (`make e2e-web`).
  - Next step: fix the engine issues listed in AUDIT.md (signal dates one day early, bull target below trigger, pattern status) if the user agrees.
