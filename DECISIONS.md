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
