# DECISIONS.md

Format: decision — alternatives — reason.

## Milestone 1
- **One root `pyproject.toml` that ships the packages `engine`, `backend` and `mcp_server`.** Alternative: a separate `backend/pyproject.toml`. Reason: the MCP server and backend share the engine, a single editable install keeps imports simple, and `session_start.sh` already handles a root pyproject.
- **The repository is named `Technical-Analyst`, not `Technical-Analysis`.** The repo already existed under that name. Nothing in the code depends on it.
- **The starter kit was committed to `main` as the base commit.** The repo was empty, and the build PRs need a `main` to target. All build work happens on session branches.
- **Frontend toolchain:** Vite 6, React 18, TypeScript 5, Tailwind 3, Vitest 3, ESLint 9 flat config. Alternative: Tailwind 4. Reason: Tailwind 3 has stable PostCSS integration. ESLint is pinned to 9 because `@eslint/js@10` requires ESLint 10, which conflicts with the react-hooks plugin peer range.
- **Lightweight Charts 5.x** with the attribution logo left on, as the licence requires.
- **Dev servers:** `make dev` runs uvicorn on :8000 and Vite on :5173. Vite proxies `/api`, `/auth` and `/ws`, so the UI calls the API same-origin. This also works in Codespaces with one forwarded UI port.
- **Indian cost rates** in `config/costs.yaml`: STT 0.1% each side (delivery), NSE transaction charge 0.00297%, BSE 0.00375%, SEBI fee ₹10/crore, stamp duty 0.015% on buy, GST 18%. These are the schedule effective 1 Oct 2024, taken from published NSE circulars and broker calculators as known at build time. The NSE/broker calculator pages could not be fetched from the sandbox to re-verify, so check them again before relying on absolute cost figures.

## Milestone 2
- **Fixtures are recorded as parquet DataFrames** (`scripts/record_fixtures.py` writes `tests/fixtures/yf/`), not vcrpy cassettes. Alternative: vcrpy / pytest-recording. Reason: yfinance ≥0.2.4x uses `curl_cffi`, which vcrpy cannot intercept. The provider takes an injectable `fetch` function, so tests replay the real recorded frames through the same normalisation code (`tests/replay.py`).
- **Data-layer package is `backend/data/`** (models, cache, calendar, resolver, resample, router, providers). The MCP server imports it from there. `engine/` stays pure computation over DataFrames.
- **Weekly and monthly bars are resampled from daily bars** in exchange-local time and labelled with the first trading day of the period. Yahoo's NSE weekly bars are Monday-anchored and miss Saturday special sessions.
- **Intraday intervals fall back to resampling** from the next finer interval when the native fetch fails (5m→15m/30m/1h), anchored to the session open (09:15 IST).
- **"As traded" prices from Yahoo are split-adjusted but not dividend-adjusted.** Yahoo does not serve fully unadjusted OHLC. Upstox candles (milestone 9) are truly as-traded. The UI note says this.
- **Symbol resolver** uses a seed list (`engine/data/instruments.json`: Nifty 50 with BSE codes, sectors and sector indices, plus key indices and US large caps) first, then live Yahoo search. This makes "500325", "reliance" and "AAPL" resolve offline and fast.
- **Sector benchmarks:** Nifty sectoral indices on Yahoo (`^CNXIT`, `^NSEBANK`, `^CNXENERGY`, …). US stocks use SPDR sector ETFs (XLK, …), with ^GSPC as the benchmark.
- **Market calendar:** `pandas_market_calendars` XNSE for NSE/BSE and NYSE for US. FX and commodities use a simple 24x5 calendar.

## Milestone 3
- **EMA seeding:** `ewm(span, adjust=False, min_periods=n)`, which matches `ta` exactly. **Wilder smoothing** (RSI, ATR, ADX) is seeded with the SMA of the first n values, as Wilder defined it. `ta`'s EWM-seeded RSI converges to it within 1e-6 after the 300-bar warm-up used in the tests.
- **`ta` bugs found during cross-checks; our implementation follows the standard definition:**
  - ADX: `ta`'s smoothing loops stop one bar early, so its last ADX/DI value is invalid. Cross-checks exclude the final bar.
  - PSAR: `ta` clamps the SAR to the bar i-2 extreme first and the i-1 extreme second, and in downtrends assigns by label (a no-op on a DatetimeIndex). We use Wilder's rule: the SAR never goes inside either of the prior two bars. `psar(clamp="ta")` reproduces `ta`'s order, used only to validate the rest of the algorithm on a RangeIndex.
  - OBV: `ta` adds volume on unchanged closes. Granville's OBV adds 0. Cross-checked on bars where the close changed.
- **Stochastic (14,3,3) is the slow stochastic:** %K = SMA3(fast %K), %D = SMA3(%K).
- **Keltner** = EMA(20) ± 2×ATR(10). The SPEC says "(20, 2×ATR)" without an ATR period, and 10 is the common default (and `ta`'s).
- **Aroon** follows `ta`/TA-Lib: window n+1, and ties go to the oldest extreme.
- **Ichimoku** lines are computed unshifted. The chart shifts spans A/B forward 26 bars and the chikou back 26.
- **Session VWAP** uses the typical price until the session has volume, because Yahoo's NSE opening 5m bar often reports 0 volume.
- **12-1 month ROC** uses 252/21 trading days.

## Milestone 4
- **Overlay schema** (`engine/overlay.py`): one generic shape (line, hline, zone, marker, label, polyline, box, cone). It has a role (support/resistance/bull/bear/…) and an `explain` string, which powers the click-through "why was this detected".
- **ZigZag** is an alternating state machine on highs and lows. A swing is confirmed when price reverses k×ATR(14), with ATR measured at the extreme bar. `confirmed_index` records when the swing became knowable, and a test checks there is no look-ahead.
- **Trend classification** compares the last two swing highs and lows. Swings within 0.25×ATR count as equal, which gives a range.
- **Fractals:** strictly above the n bars before and not below the n bars after, so the first bar of a flat top counts as the pivot.
- **Dominant swing (Fibonacci anchor):** the largest leg by absolute move among legs ending in the last 250 bars, including the live leg from the last confirmed swing to the latest extreme.
- **Level scoring:** base tool weights (`engine/levels.py: TOOL_WEIGHTS`, e.g. swing 2, ATH 2, SMA200/52w/HVN 1.5, pivots 0.75, round 0.5). Weekly candidates count ×1.5. The touch bonus is 1 + 0.15×min(touches, 8), where a touch is a separate approach within 0.25×ATR. Clustering is greedy and 1-D: a candidate joins a cluster while it is within 0.5×ATR of the cluster's lowest member. Zones are classified as support or resistance by their midpoint relative to the last close. Zones more than 25 ATR away are ignored.
- **Classic pivots** are taken from the previous completed **month** for daily analysis.
- **Candle confirmation:** the next bar closes beyond the signal bar's close in the signal's direction. Trend context means the prior close is below/above its SMA10 and below/above the close 5 bars earlier. Neutral signals (plain doji) are not reported at levels.
- **Trendlines:** every pair of the last 15 pivots in the lookback is tried. A candidate needs ≥3 touches within 0.25×ATR and ≤1 close through the line between its anchors. Lines are ranked by touches − 2×violations, preferring recent ones. At most 2 per side are kept.

## Milestone 5
- **Pattern swings use a finer ZigZag (k = 1.5×ATR)** than the trend structure (2.5 daily / 2 weekly), so smaller formations such as shoulders and handles show up.
- **Shared lifecycle** for every pattern:
  - forming: complete, but no close beyond the breakout level.
  - confirmed: closed beyond the breakout level. Volume-confirmed when breakout volume ≥ 1.5× the prior 50-bar average.
  - target hit.
  - failed: either closed through the invalidation level before breaking out, or moved less than 5% beyond the breakout before closing back through it (Bulkowski's definition).
  - A forming pattern that does not break out within 60 bars is dropped.
  - The breakout scan only looks at bars after the pattern's last point, and a test checks there is no look-ahead.
- **Geometric tolerances:**
  - Double/triple tops and bottoms: peaks within 3%, a valley at least 3×ATR deep, at least 10 bars long.
  - Head & shoulders: head ≥ 0.5×ATR beyond the shoulders, shoulders within 5% of the head price, height ≥ 2×ATR. The sloped neckline must not cut the shoulders. It is "complex" when another swing matches the shoulder level within 40 bars.
  - Triangles, rectangles, wedges and broadening formations: 4–7 alternating swings over 15–250 bars, each boundary fitted within 0.5×ATR, ≥90% of closes inside. A boundary is "flat" if it drifts ≤1×ATR over the pattern. Converging means the end width is under 0.8× the start width; diverging means over 1.2×.
  - Flags and pennants: a pole ≥4×ATR within 15 bars, a 5–20 bar consolidation narrower than half the pole, with no new extreme and a retracement under 50%. The pattern ends at the bar before price exits the channel.
  - Cup with handle (O'Neil): cup 7–65 weeks, 12–33% deep, rims within 5%, bottom in the middle 60%. The handle lasts 1–4 weeks, stays in the upper half, retraces ≤15%, and has lower average volume than the cup.
  - Rounding bottom: a quadratic fit with R² ≥ 0.7, vertex in the middle half, ends within 10% of each other, depth ≥ 4×ATR.
  - Bump-and-run: a lead-in regression line over the first 60% of a 160-bar window. The bump must deviate ≥2× the lead-in's maximum deviation and ≥3×ATR, on a slope ≥1.5× steeper.
  - Island reversal: gap, 1–15 bars, then an opposite gap with no overlap.
- **Targets:** measured moves (height added at the breakout). Wedges and bump-and-run target a return toward the pattern start, as Bulkowski observes. Flags and pennants project the pole.
- **`bulkowski.json` holds approximate statistics** (average move %, failure rate %) recalled from Bulkowski's Encyclopedia and thepatternsite.com, flagged `approximate: true`. The source could not be fetched from the sandbox to verify them. `performance_rank` and `failure_rank` are computed within this table, per breakout direction, rather than copied as Bulkowski's own rank numbers. Verify the figures before quoting them.

## Milestone 6
- **NSE data comes from the public file archives** (`nsearchives.nseindia.com`): the security-wise bhavcopy with delivery %, the UDiFF F&O bhavcopy (futures and options OI) and `sec_list.csv` (price bands). The `www.nseindia.com` JSON API is blocked from data-centre IPs (Akamai "Access Denied"), while the archives are reachable and stable. The archives have no FII/DII cash-flow file, so FII/DII still uses `api/fiidiiTradeReact`. In the cloud sandbox it reports "unavailable". The regime engine takes a flows DataFrame, so a later milestone can accumulate the daily API rows into DuckDB on machines where the API works.
- **NSE fixtures keep the original file formats**, filtered to the fixture symbols (`tests/fixtures/nse/`), so the real parsers are exercised. Recorded with `scripts/record_nse_fixtures.py`.
- **Breadth and the RS quintile use the Nifty 50 seed list** as the universe, with 3 years of daily constituent history (fixtures `universe_*`). Nifty 500 breadth would need ~500 symbols and is deferred.
- **RRG** is an open approximation of JdK RS-Ratio/RS-Momentum, since the original is proprietary. On the weekly ratio: EMA(10) smoothing, then RS-Ratio = 100 + 14-week z-score, and RS-Momentum = 100 + 14-week z-score of RS-Ratio's weekly change.
- **Mansfield RS (daily form)** = ratio / SMA(ratio, 252) − 1, in percent. An **RS new high/low** means the ratio is at its 252-day extreme. The **universe quintile** ranks the 6-month return relative to the benchmark (5 = top).
- **Regime label:** risk-on when the index is above a rising 200-DMA and breadth above 200-DMA exceeds 60%; risk-off when it is below a falling 200-DMA and breadth is under 30%; otherwise neutral. The 200-DMA counts as flat if it moved less than 0.25% over 20 sessions.
- **F&O OI quadrant** uses the near-month future's price change and the total futures OI change across expiries. PCR = put OI / call OI for the nearest option expiry (the all-expiries PCR is also reported).
- **Price band:** a symbol missing from `sec_list` but in F&O has no fixed band (NSE uses dynamic bands). "Near circuit" means within 1% of either band limit.
- **Results reaction** measures from the close before the announcement to the close of the first session that could react: the same day for pre-market or intraday releases, the next session for releases after the exchange close. Results dates come from Yahoo (`get_earnings_dates`), because the NSE event calendar API is blocked here.

## Milestone 7
- **Plans are long-only.** Indian cash/delivery equity cannot be held short overnight. A score below +20 returns "no trade" with the level that would change it, plus bull/base/bear scenarios.
- **Graded sub-scores** (`engine/score.py`). `lerp(x, lo, hi)` maps the SPEC thresholds linearly onto −1…+1.
  - Primary trend = 0.4×weekly structure + 0.3×(close vs 40-week MA, ±10%) + 0.3×(MA slope over 10 weeks, ±5%).
  - Intermediate = 0.6×MA stack (price/20/50/200) + 0.4×DI sign × ADX strength (0 at ADX 15, full at 25).
  - Momentum = mean of RSI regime (20-bar range held within 40–80 or 20–60), MACD sign and histogram direction, and 12-1 ROC (±20%).
  - RS = mean of RS-line 52-week position or new high/low, universe quintile and Mansfield (±10).
  - Volume = mean of OBV confirmation, CMF (±0.1) and delivery trend.
  - Pattern & level: a confirmed bullish or bearish pattern counts ±1 (forming ±0.3), plus up to ±0.7 for being within 1 ATR of the strongest support or resistance.
  - Regime = mean of index vs 200-DMA (±1 / ±0.5) and breadth (30–60%).
- **Confidence:** starts at High when weekly and daily agree and ≥3 families align; Medium when only one of the two holds; Low otherwise. It drops a grade each for ADX < 20, conflicting timeframes, an event in the window, and degraded or delayed data. Without a live feed, data is always "delayed", so confidence is capped at Medium. Missing FII/DII flows alone do not count as degraded.
- **Entries:**
  - T1 is a confirmed bullish candle at support (when price is within 1 ATR of support), or else a breakout: a forming bullish pattern's breakout level, or else the nearest resistance within 3 ATR.
  - T2 zone: from the highest of (first support below T1, Fib 50% of an up leg, T1 − 1.5 ATR) up to the breakout level.
  - T3 estimate: the larger of T1 + 1.5 ATR and the last swing high above T1. It is updated after entry.
- **Stop:** the wider of structural (support zone low − 0.25/0.35/0.5 ATR) and volatility (2/2.5/3 ATR) for Swing/Positional/Long-term, and always below every entry zone.
- **Sizing:** N = budget / Σ wᵢ(entryᵢ − stop), and each tranche quantity is floored, so total risk ≤ capital × r. N is also capped so that filling every tranche at the top of its zone stays ≤ capital (no leverage).
- **Gap-risk size:** the 95th percentile of adverse overnight gaps over the last 750 sessions.
- **Expected holding periods** for the time stop: Swing 10, Positional 40, Long-term 120 sessions.
- **Scenario probabilities** come from `SetupStats` (backtest hit rate, stop rate, sample size). Until the backtest runs they show "pending backtest".
- **F&O expiry:** taken from the F&O bhavcopy when available, else the last Tuesday of the month (NSE's monthly expiry day since September 2025). Nifty rebalancing dates are approximate (end of March/September).
- **Sector ETFs** (XLK, XLF, …) are added to the resolver seed list as US sector benchmarks.

## Milestone 8
- **The historical score is the indicator-computable subset.** Each backtest bar runs `compute_score` on the weekly trend (40-week MA ≈ SMA200 with its 50-day slope), the daily stack/ADX, momentum, RS (with a benchmark), volume and regime. The pattern/level component scores 0, because re-running pattern detection per bar would take minutes. Its role is played by the breakout trigger: close above the prior N-bar high on ≥1.5× the 50-day volume.
- **Order handling:**
  - Signals are evaluated at bar t's close. Market orders (T1, T3, exits) fill at bar t+1's open.
  - Resting orders (stop, T2 limit at the breakout/throwback level, targets) fill at their level, or at the open when price gaps through.
  - Slippage (0.05%) worsens every fill. Costs per order come from `config/costs.yaml`.
- **Exits:**
  - Target 1 = 2R: sell 33%, then move the stop to the average entry (breakeven).
  - Target 2 = 3.5R: sell half of the remainder. This approximates the measured target, which can't be re-derived per bar.
  - Runner: Chandelier (Positional), the 20-day low (Swing), or SMA200 ≈ 40-week MA (Long-term).
  - Time stop: no 1R excursion within the horizon's holding period. Thesis stop: score < 0.
- **Sizing** uses the equity at entry: n = equity × r / Σ wᵢ(refᵢ − stop), capped so the whole position fits in cash. T1 buys 40% of n.
- **Walk-forward:** rolling 3-year in-sample / 1-year out-of-sample windows, stepping 1 year. The in-sample objective is expectancy in R (at least 3 trades), searched over an 18-combination grid (entry score 20/30/40 × breakout 20/55 × stop 2/2.5/3 ATR). The **overfitting warning** fires when combinations × windows exceeds half the out-of-sample trade count.
- **Setup statistics for scenarios:** hit rate = trades that reached Target 1; stop rate = trades stopped before Target 1. When the stock has fewer than 30 trades, `pooled_stats` adds sector peers, weighted by trade count.
- **Cost-rate verification:** the rates in `config/costs.yaml` match the NSE schedule effective 1 Oct 2024 (transaction charge 0.00297%) and the post-2023 STT and stamp-duty rates. The live NSE and broker calculators are unreachable from the sandbox, so this could not be re-checked online during the build.

## Milestone 9
- **Provider order** in the router: Upstox (INR, when logged in), Kite (INR, when a Connect key and token exist), yfinance, Alpha Vantage (daily only, budgeted), Twelve Data (non-INR only, budgeted). Unavailable providers are skipped, and each response records its source.
- **The engine always analyses adjusted daily history from yfinance** (long, corporate-action adjusted), even when Upstox serves the chart's live candles. Upstox candles are as traded. Without a live feed, analyses are labelled delayed.
- **Upstox V3:**
  - OAuth authorisation-code flow, with `UPSTOX_REDIRECT_URI` from `.env`. The token is stored in `data/cache/upstox_token.json` and treated as expiring at 03:30 IST.
  - The instrument master (`complete.json.gz`) is cached daily. Candles come from `/v3/historical-candle` plus the intraday endpoint; quotes from `/v3/market-quote/ltp`.
  - The Market Data Feed V3 WebSocket is authorised via `/v3/feed/market-data-feed/authorize`. `upstox-python-sdk` is a dependency only for its `MarketDataFeedV3_pb2` protobuf classes; the feed client itself is ours, built on `websockets` with reconnect backoff.
- **Kite** is optional and REST-only: login checksum flow, instruments CSV, historical candles, `/quote/ohlc`. Its stream polls every 2 s, because KiteTicker would need the extra `kiteconnect` package.
- **Request budgets** (`backend/data/providers/budget.py`) persist to disk and fail fast with `BudgetExceeded`, without sleeping: Alpha Vantage 25/day and 5/min, Twelve Data 800/day and 8/min. Alpha Vantage is reached only after yfinance fails, or for news sentiment on demand.
- **Streaming:**
  - One hub task per symbol fans out to all WebSocket clients and is cancelled when the last client leaves.
  - Message types: `hello`, `tick`, `candle` (with `closed`), `light` (zone distances + plan tracker, sent on every tick), `analysis` (full re-run on every candle close) and `status` (market closed heartbeat).
  - Live candles are seeded from the provider's latest bar; late ticks for closed buckets are ignored. Upstox cumulative volume (`vtt`) is differenced into per-bucket volume.
- **Storage:** DuckDB (`data/cache/ta.duckdb`) holds analysis snapshots (score history, used for score-band alerts), drawings, plan state (taken tranches) and accumulated FII/DII rows. Parquet holds the price cache.
- **Tests never hit broker or data APIs:** `httpx.MockTransport` for Upstox, Kite, Alpha Vantage and Twelve Data, a protobuf message built with the SDK classes for feed decoding, and recorded fixtures for yfinance and NSE. `pytest-timeout` (300 s) guards CI against hangs.

## Milestone 10
- **State:** a single Zustand store. UI preferences persist in localStorage (symbol, interval, overlays, panes, parameters, capital/risk, watchlist, dark mode, drawings cache). Data fetching uses plain `fetch` with effect hooks; TanStack Query was not needed for this data flow. `?symbol=` and `?interval=` in the URL override the stored symbol, which the MCP `open_chart` tool relies on.
- **Chart engine:** Lightweight Charts v5 with native panes (`addSeries(..., paneIndex)`) and pane stretch factors (main ≈ 2× the combined indicator panes). One custom `ISeriesPrimitive` (`OverlayPrimitive`) draws every engine overlay (zones, horizontal lines, segments, pattern polylines, the volatility cone, the volume profile on the right edge) in bitmap space. A second instance draws user drawings above it. Candle signals and backtest trades use `createSeriesMarkers`; signal markers carry no text, to keep the chart readable.
- **Time axis:** data stays in UTC; tick marks and the crosshair are formatted in the exchange timezone with `Intl.DateTimeFormat`, rather than shifting timestamps. 70 whitespace bars are appended after the last candle, so projections (cone, Ichimoku spans shifted +26) have time slots. Indicator series are clipped to the candle range: extra history would widen the shared time scale. That was a real bug caught by the Playwright screenshot.
- **Drawing tools:** trendline (extended), horizontal ray, Fibonacci retracement/extension, rectangle zone, and measured move (projects the A→B move from B). Click places points; click selects; drag moves a handle or the whole drawing; Delete removes it. Drawings persist to localStorage and to the backend (`/api/drawings`, DuckDB).
- **Explainability:** clicking any zone, line, pattern, plan level or the cone opens a modal with the engine's `explain` text. Each score-table row shows its raw inputs on hover. Every tab ends with a source and as-of tag, and an amber banner lists delayed or unavailable inputs.
- **Live updates:** one WebSocket per selected symbol. Ticks update the price and status, candle messages update the matching interval's last bar, light messages refresh the plan tracker, and a re-analysis is fetched when the server's re-computed score moves ≥0.5.
- **Multi-chart:** a 2 or 4 chart grid (default intervals 1d/1wk/1h/15m), each cell with its own symbol and interval, crosshair synced by time.
- **ESLint:** `@typescript-eslint/no-explicit-any` is off. The API's nested analysis payload is typed only where the UI depends on its shape.
- **E2E harness:** `tests/e2e/fixture_server.py` serves the API and the built UI from recorded fixtures, and `tests/e2e/smoke.mjs` (Playwright, system Chrome) checks chart load time and console errors and writes screenshots to `docs/screenshots/`.

## Milestones 11–12
- **The MCP SDK is pinned to `mcp>=1.2,<2`.** The SPEC names FastMCP, which SDK 2.x renamed to `MCPServer` along with other API changes. Moving to v2 is a mechanical rename when wanted.
- **MCP tools call the same `Workspace` service** as the REST API, so results, sources and timestamps are identical. `analyze_stock` drops the chart-overlay geometry, which is useless in a conversation, and `backtest_setup` drops trade lists and curves. There are no order tools. `open_chart` returns `UI_BASE_URL/?symbol=…&interval=…`, which the UI reads on load.
- **`.mcp.json`** registers the local server (`.venv/bin/python -m mcp_server.server`). The external MCPs (Zerodha Kite hosted MCP, Alpha Vantage MCP, a yfinance MCP) are listed under `_optional_external_servers`, because they need keys or logins; the README gives the `claude mcp add` commands.
- **Reports:**
  - `backend/report.py` builds one content model (`sections`) and renders it to `.docx` (python-docx, blue headings, "Light Grid Accent 1" tables) and to self-contained HTML (inline CSS, base64 chart).
  - The annotated chart snapshot is rendered server-side with matplotlib (candles, SMA50/200, top zones within the plotted range, active patterns, plan stop/entries/targets), so reports need no browser.
  - A 10-year backtest (without walk-forward, to keep it fast) is included when it runs.
  - Reports are written to `reports/` (git-ignored; `REPORTS_DIR`) and served by `GET /api/report/{symbol}?format=docx|html`.

## Milestone 13
- **The price-band small cap is A2ZINFRA.NS** (5% band in NSE `sec_list`). SUZLON, which the earlier fixtures used, is now in F&O and has no fixed band.
- **Price bands use the exchange's as-traded previous close** from the NSE bhavcopy, not Yahoo's adjusted close. The end-to-end run caught Yahoo's previous close for A2ZINFRA being ~5% off, which made a 5%-band stock look up 10%. With the bhavcopy close, the stock sits exactly at its upper circuit. A price outside the computed band is flagged with a note rather than shown as a negative distance.
- **"Active" patterns** in the analysis are those completing in the last 150 bars that are still forming or broke out in the last 60 bars. Older confirmed breakouts are history, and drawing them all cluttered small-cap charts (found in the A2ZINFRA screenshot).
- **CI runs the Playwright smoke test** (RELIANCE.NS, AAPL) against the fixture server with a bundled Chromium. `playwright@1.63.0` is pinned as a frontend dev dependency to match the cloud sandbox's preinstalled version; locally the script uses `$CHROME_PATH`.
- **Acceptance timings** on recorded data in the sandbox: chart visible in 0.4–0.65 s for each symbol (SPEC: 3 s cached / 10 s cold), no console errors, 10-year backtest ≈1 s (SPEC: < 20 s).

## Milestone 14 — final review
- Reviewed every entry above against the code; all still hold. Superseded or refined points:
  - Milestone 2's fixture symbol list gained `A2ZINFRA.NS` (milestone 13).
  - The FII/DII source (milestone 6) is now accumulated into DuckDB by the workspace (milestone 9).
  - "Active patterns" was narrowed in milestone 13.
- **Known limitations, documented for users:**
  - Bulkowski statistics are approximate (flagged in data and UI).
  - Indian cost rates should be re-checked against a broker calculator periodically.
  - FII/DII and the NSE JSON APIs are blocked from data-centre IPs.
  - Yahoo's BSE history is unreliable, so BSE symbols analyse best with Upstox.
  - The historical backtest score omits the pattern/level component.
  - RRG is an open approximation of the proprietary JdK indicator.
- **Documentation:**
  - `README.md` covers local setup in 6 steps and Codespaces in 5, plus the API key guide, MCP setup (`claude mcp add` commands) and a commands table.
  - `docs/METHODOLOGY.md` documents Sections 4–7 with the formulas exactly as implemented.

## After milestone 14: `/technicals` command
- **`/technicals <stock> [horizon] [capital] [risk%] [backtest] [report]`** is a project slash command (`.claude/commands/technicals.md`). It drives the MCP tools and formats one compact report.
- **`analyze_stock` returns a compact summary by default** (≈11 KB instead of ≈180 KB). Swing lists, every level cluster with its members, chart overlays and the seasonality heatmap overflowed chat limits. `detail=true` still returns everything.
- **The Nifty 50 universe** (breadth and RS quintile) is fetched with one bulk `yf.download(period="2y")` and cached per day, instead of 50 full-history requests. A cold first analysis dropped from over 60 s (MCP timeout) to about 28 s; later stocks take about 5 s. Replay providers in tests keep the per-symbol path.
- **Store switched from DuckDB to SQLite (WAL)**, reopening the milestone 9 decision. DuckDB lets only one process open a database file for writing, so `make dev` and the MCP server (started by Claude) locked each other out. The `/technicals` test caught this. The SPEC allows "DuckDB (or SQLite)". The file is `data/cache/ta.sqlite`.
- **Live dashboard in Claude: "Live Technicals"** (https://claude.ai/artifact/T92h6GU9mHaPcnLTYR8Gac).
  - It is a published page that declares the `mcp` capability for `host:technical-analysis`, the user's local server reached through the Claude desktop app.
  - It polls the new `live_snapshot` tool with `watchTool`, `refetchInterval` 30 s (the runtime's floor). `live_snapshot` returns the quote, recent candles and the compact analysis and plan in one read-only call.
  - Read tools carry `readOnlyHint` so the app can poll them without asking for confirmation each time.
  - Host servers only answer inside the Claude app for the page's owner, so a browser tab shows setup steps. Web and mobile would need the server hosted as a remote connector (not done: it needs a hosting account).
- **`make claude-desktop`** writes the server entry into `claude_desktop_config.json` (macOS, Windows, Linux), backing up the old file. **`make skill-zip`** packages `claude-skill/technicals/SKILL.md` for upload as a Claude skill.
- **Hosted web app on Vercel** (`api/index.py` + `web/index.html`), because the user has no Claude desktop app. `/?s=RELIANCE` shows the live page, which re-polls `/api/snapshot` every 30 s. `/api/brief` returns a plain-text summary that the claude.ai `technicals` skill fetches.
  - Core dependencies are slimmed to what the web app needs. `uvicorn[standard]`, pyarrow, matplotlib, python-docx, the Upstox SDK, websockets and mcp moved to the `full` extra, which `make setup` installs.
  - On Vercel the price cache is in memory and files go to `/tmp`. Compact/snapshot logic moved to `backend/services/snapshot.py`, shared by MCP and the web app. NSE bhavcopies are fetched in parallel.

## Web redesign (institutional UI): Markets home, command palette, stock page
- **Kept the hosted app build-free (vanilla JS), not the React `frontend/`.** The Vercel function rewrites every path, so there are no static asset URLs. `api/index.py` inlines `web/app.css`, `web/app.js` and `web/universe.json` into `web/index.html` at import. It is one request per page, the universe is ready instantly for search, and no Node build runs on Vercel.
- **Universe = Nifty Total Market (752), from NSE's index constituent CSV.** niftyindices.com refuses automated clients, so `scripts/build_universe.py` reads the identical file on nsearchives.nseindia.com. A copy is kept in `tests/fixtures/web/`, and a test checks that `web/universe.json` matches it.
- **Sectors.** NSE's `Industry` column is the macro-sector level. Financial Services is split into Banks – Private / Banks – PSU / Insurance / Capital Markets / NBFC & Housing Finance, and Automobile into OEMs vs Auto Components, using explicit symbol lists in the script. Changes to the brief's example list:
  - NSE "Services" (ports, logistics, airlines, staffing) became **Logistics & Business Services**.
  - Paytm and Pine Labs went to IT & Tech.
  - Forest Materials (JK Paper) went to Diversified.
  - IDBI and J&K Bank went to Private (RBI's classification).
- **Sector prices load lazily.** A new `/?api=quotes` endpoint fetches the last two daily closes per symbol in one bulk yfinance call (≤150 symbols), cached 60 s. It runs only when a sector is opened, so the home page costs no data calls. Open sectors refresh every 60 s.
- **Market pill** uses `/?api=market` (XNSE exchange calendar, so holidays count), re-checked every 5 min. If that call fails, it falls back to Mon–Fri 09:15–15:30 IST.
- **Light theme only, Inter with tabular figures, IBM Plex Mono for source strings.** Green and red are reserved for price direction and bull/bear tags; everything else is navy and greys. Times are shown in IST. Plain dates from the engine (YYYY-MM-DD) are printed as given, never shifted through a time zone. Large INR amounts use lakh/crore.
- **Default chart interval is 1D** (was 5m); the analysis is daily-based and 1D carries every level line in context. 1m was dropped from the switcher (Yahoo keeps only 7 days of it).
- **Engine numbers untouched.** Issues found during the audit are listed in AUDIT.md, not fixed.
